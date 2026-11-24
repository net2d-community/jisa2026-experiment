"""
dsm2cli_verifier — avaliador de referência determinístico para DSM→CLI.

O DSM define O QUE deve ser configurado (cada campo folha é um requisito).
A sintaxe por plataforma define COMO cada requisito é expresso.
Decisões não óbvias são "chaves de política" explícitas (STRICT / LENIENT).

Plataformas: cisco (NX-OS), arista (EOS), huawei (VRP).
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

# ----------------------------------------------------------------------------
# Políticas
# ----------------------------------------------------------------------------
STRICT = {
    "name": "strict",
    # prompt translator_v1, regra 7: "exit" é proibido; 'quit' (VRP) é tratado como equivalente
    "exit_quit_allowed": False,
    # aspas na descrição viram parte do texto na maioria das plataformas
    "accept_quoted_description": False,
    # VRP possui o comando 'name' na VLAN view; 'description' não define o nome
    "huawei_vlan_description_as_name": False,
    # pré-requisitos de plataforma ausentes do DSM (NX-OS feature interface-vlan; VRP ipv6/ipv6 enable)
    "require_platform_prereqs": True,
    # linhas não reconhecidas (não pedidas pelo DSM) invalidam a tradução
    "unknown_lines_invalidate": True,
    # VRP: porta hybrid (pvid + untagged + tagged) como realização de mode=tagged
    "huawei_accept_hybrid": False,
}
LENIENT = {
    "name": "lenient",
    "exit_quit_allowed": True,
    "accept_quoted_description": True,
    "huawei_vlan_description_as_name": True,
    "require_platform_prereqs": False,
    "unknown_lines_invalidate": False,
    "huawei_accept_hybrid": True,
}
# Recomendada: apenas as chaves com fundamento técnico verificável em documentação de fabricante
# (pré-requisitos que falham num equipamento sem estado prévio; 'name' é o comando de nome de VLAN no VRP).
RECOMMENDED = dict(LENIENT, name="recomendada",
                   require_platform_prereqs=True,
                   huawei_vlan_description_as_name=False)
POLICIES = {"strict": STRICT, "recomendada": RECOMMENDED, "lenient": LENIENT}

# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------
def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())


def norm_ifname(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def platform_of(manufacturer: str) -> str:
    m = (manufacturer or "").lower()
    if "cisco" in m:
        return "cisco"
    if "arista" in m:
        return "arista"
    if "huawei" in m:
        return "huawei"
    raise ValueError(f"plataforma não suportada: {manufacturer}")


def parse_vlan_list(text: str, platform: str) -> Optional[Set[int]]:
    """'10,20,30' / '10-30' (cisco/arista) ; '10 20 30' / '10 to 30' (huawei). None = 'all'."""
    t = norm_space(text).lower()
    if t in ("all",):
        return None
    out: Set[int] = set()
    if platform == "huawei":
        toks = t.split(" ")
        i = 0
        while i < len(toks):
            if i + 2 < len(toks) and toks[i + 1] == "to":
                a, b = int(toks[i]), int(toks[i + 2])
                out.update(range(a, b + 1))
                i += 3
            else:
                out.add(int(toks[i]))
                i += 1
    else:
        for part in re.split(r"[,\s]+", t):
            if not part:
                continue
            if "-" in part:
                a, b = part.split("-", 1)
                out.update(range(int(a), int(b) + 1))
            else:
                out.add(int(part))
    return out


def mask_to_prefix(mask: str) -> Optional[int]:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except Exception:
        return None


def parse_ipv4(arg: str) -> Optional[Tuple[str, int]]:
    """'A/P' | 'A MASK' | 'A P' -> (addr, prefix)."""
    a = norm_space(arg)
    m = re.fullmatch(r"(\d+\.\d+\.\d+\.\d+)/(\d{1,2})", a)
    if m:
        return m.group(1), int(m.group(2))
    m = re.fullmatch(r"(\d+\.\d+\.\d+\.\d+) (\d+\.\d+\.\d+\.\d+)", a)
    if m:
        p = mask_to_prefix(m.group(2))
        return (m.group(1), p) if p is not None else None
    m = re.fullmatch(r"(\d+\.\d+\.\d+\.\d+) (\d{1,2})", a)
    if m:
        return m.group(1), int(m.group(2))
    return None


def parse_ipv6(arg: str) -> Optional[Tuple[str, int]]:
    a = norm_space(arg)
    m = re.fullmatch(r"([0-9a-fA-F:]+)/(\d{1,3})", a) or re.fullmatch(r"([0-9a-fA-F:]+) (\d{1,3})", a)
    if not m:
        return None
    try:
        return str(ipaddress.IPv6Address(m.group(1))), int(m.group(2))
    except Exception:
        return None


def unquote(s: str) -> Tuple[str, bool]:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return s[1:-1], True
    return s, False


# ----------------------------------------------------------------------------
# Derivação de requisitos a partir do DSM
# ----------------------------------------------------------------------------
@dataclass
class Requirement:
    rid: str
    dsm_path: str
    kind: str          # ex.: vlan_exists, vlan_name, if_exists, if_desc, if_enabled, ...
    expected: object
    context: str       # global / vlan <vid> / interface <name>
    source: str = "dsm"  # dsm | prereq


def derive_requirements(dsm: dict, platform: str) -> List[Requirement]:
    it = dsm["interface"]
    ifn = it["name"]
    reqs: List[Requirement] = []
    vlan_objs: Dict[int, Tuple[str, str]] = {}  # vid -> (name, path_prefix)

    def add_vlan(obj: dict, path: str):
        vid = int(obj["vid"])
        if vid not in vlan_objs:
            vlan_objs[vid] = (obj.get("name"), path)

    if "untagged_vlan" in it:
        add_vlan(it["untagged_vlan"], "interface.untagged_vlan")
    for i, v in enumerate(it.get("tagged_vlans") or []):
        add_vlan(v, f"interface.tagged_vlans[{i}]")
    if "vlan" in it:
        add_vlan(it["vlan"], "interface.vlan")

    for vid, (name, path) in sorted(vlan_objs.items()):
        reqs.append(Requirement(f"vlan{vid}.exists", f"{path}.vid", "vlan_exists", vid, "global"))
        if name is not None:
            reqs.append(Requirement(f"vlan{vid}.name", f"{path}.name", "vlan_name", name, f"vlan {vid}"))

    ctx = f"interface {ifn}"
    reqs.append(Requirement("if.exists", "interface.name", "if_exists", ifn, "global"))
    if "description" in it:
        reqs.append(Requirement("if.description", "interface.description", "if_desc", it["description"], ctx))
    if "enabled" in it:
        reqs.append(Requirement("if.enabled", "interface.enabled", "if_enabled", bool(it["enabled"]), ctx))
    mode = it.get("mode")
    if mode:
        reqs.append(Requirement("if.mode", "interface.mode", "if_mode", mode, ctx))
        if "untagged_vlan" in it:
            vid = int(it["untagged_vlan"]["vid"])
            kind = "if_access_vlan" if mode == "access" else "if_native_vlan"
            reqs.append(Requirement("if.untagged_vlan", "interface.untagged_vlan.vid", kind, vid, ctx))
        if mode == "tagged" and it.get("tagged_vlans"):
            vids = sorted(int(v["vid"]) for v in it["tagged_vlans"])
            reqs.append(Requirement("if.tagged_vlans", "interface.tagged_vlans", "if_allowed", vids, ctx))
    if "ipv4" in it:
        v4 = it["ipv4"]
        reqs.append(Requirement("if.ipv4", "interface.ipv4", "if_ipv4",
                                (v4["address"], int(v4["prefix_length"])), ctx))
    if "ipv6" in it:
        v6 = it["ipv6"]
        reqs.append(Requirement("if.ipv6", "interface.ipv6", "if_ipv6",
                                (str(ipaddress.IPv6Address(v6["address"])), int(v6["prefix_length"])), ctx))

    # pré-requisitos de plataforma (não estão no DSM; só exigidos na política strict)
    is_svi = ifn.lower().startswith("vlan")
    if platform == "cisco" and is_svi:
        reqs.append(Requirement("prereq.feature_interface_vlan", "(plataforma)", "prereq_nxos_feature_ifvlan",
                                True, "global", source="prereq"))
    if platform == "huawei" and "ipv6" in it:
        reqs.append(Requirement("prereq.ipv6_global", "(plataforma)", "prereq_vrp_ipv6_global",
                                True, "global", source="prereq"))
        reqs.append(Requirement("prereq.ipv6_enable", "(plataforma)", "prereq_vrp_ipv6_enable",
                                True, ctx, source="prereq"))
    return reqs


# Sintaxe aceita por plataforma, usada para documentar a tabela de requisitos
SYNTAX = {
    "cisco": {
        "vlan_exists": ["vlan {vid}", "vlan <lista contendo {vid}>"],
        "vlan_name": ["name {name}  (no contexto vlan {vid})"],
        "if_exists": ["interface {ifname}"],
        "if_desc": ["description {text}"],
        "if_enabled": ["no shutdown  (enabled=true)", "shutdown  (enabled=false)"],
        "if_mode": ["switchport mode access", "switchport mode trunk  (mode=tagged)"],
        "if_access_vlan": ["switchport access vlan {vid}"],
        "if_native_vlan": ["switchport trunk native vlan {vid}"],
        "if_allowed": ["switchport trunk allowed vlan [add] {lista}"],
        "if_ipv4": ["ip address {a}/{p}", "ip address {a} {mask}"],
        "if_ipv6": ["ipv6 address {a}/{p}"],
        "prereq_nxos_feature_ifvlan": ["feature interface-vlan"],
    },
    "arista": {
        "vlan_exists": ["vlan {vid}", "vlan <lista contendo {vid}>"],
        "vlan_name": ["name {name}  (no contexto vlan {vid})"],
        "if_exists": ["interface {ifname}"],
        "if_desc": ["description {text}"],
        "if_enabled": ["no shutdown  (enabled=true)", "shutdown  (enabled=false)"],
        "if_mode": ["switchport mode access", "switchport mode trunk  (mode=tagged)"],
        "if_access_vlan": ["switchport access vlan {vid}"],
        "if_native_vlan": ["switchport trunk native vlan {vid}"],
        "if_allowed": ["switchport trunk allowed vlan [add] {lista}"],
        "if_ipv4": ["ip address {a}/{p}", "ip address {a} {mask}"],
        "if_ipv6": ["ipv6 address {a}/{p}"],
    },
    "huawei": {
        "vlan_exists": ["vlan {vid}", "vlan batch <lista contendo {vid}>"],
        "vlan_name": ["name {name}  (no contexto vlan {vid})",
                      "[lenient] description {name}  (no contexto vlan {vid})"],
        "if_exists": ["interface {ifname}"],
        "if_desc": ["description {text}"],
        "if_enabled": ["undo shutdown  (enabled=true)", "shutdown  (enabled=false)"],
        "if_mode": ["port link-type access", "port link-type trunk  (mode=tagged)"],
        "if_access_vlan": ["port default vlan {vid}"],
        "if_native_vlan": ["port trunk pvid vlan {vid}"],
        "if_allowed": ["port trunk allow-pass vlan {lista}  (ex.: 10 20 30 | 10 to 30)"],
        "if_ipv4": ["ip address {a} {mask}", "ip address {a} {p}"],
        "if_ipv6": ["ipv6 address {a}/{p}", "ipv6 address {a} {p}"],
        "prereq_vrp_ipv6_global": ["ipv6  (system view)"],
        "prereq_vrp_ipv6_enable": ["ipv6 enable  (interface view)"],
    },
}

FORBIDDEN = {
    "cisco": [r"configure( terminal)?", r"conf t", r"end", r"copy .*", r"write( memory)?", r"wr", r"show .*",
              r"commit", r"save"],
    "arista": [r"configure( terminal)?", r"conf t", r"end", r"copy .*", r"write( memory)?", r"wr", r"show .*",
               r"commit", r"save", r"enable"],
    "huawei": [r"system-view", r"return", r"save.*", r"commit", r"display .*"],
}
NAV = {"cisco": [r"exit"], "arista": [r"exit"], "huawei": [r"quit"]}
# comandos de outra plataforma (sintaxe estrangeira => estrutural)
FOREIGN = {
    "cisco": [r"undo .*", r"port .*", r"quit", r"vlan batch .*", r"display .*", r"system-view", r"vlanif.*"],
    "arista": [r"undo .*", r"port .*", r"quit", r"vlan batch .*", r"display .*", r"system-view"],
    "huawei": [r"no .*", r"switchport.*", r"exit", r"show .*", r"configure( terminal)?", r"feature .*",
               r"end"],
}


# ----------------------------------------------------------------------------
# Parsing em contextos
# ----------------------------------------------------------------------------
@dataclass
class Line:
    no: int
    raw: str
    text: str
    ctx: Tuple
    role: str = "unknown"   # entry / nav / forbidden / foreign / structural / known / benign / prereq / unknown
    detail: str = ""


@dataclass
class IfState:
    exists: bool = False
    desc: List[Tuple[int, str, bool]] = field(default_factory=list)  # (line, text, quoted)
    shut: List[Tuple[int, bool]] = field(default_factory=list)       # (line, shutdown?)
    mode: List[Tuple[int, str]] = field(default_factory=list)
    access: List[Tuple[int, int]] = field(default_factory=list)
    native: List[Tuple[int, int]] = field(default_factory=list)
    allowed: Optional[Set[int]] = None
    allowed_all: bool = False
    allowed_lines: List[int] = field(default_factory=list)
    v4: List[Tuple[int, Tuple[str, int]]] = field(default_factory=list)
    v6: List[Tuple[int, Tuple[str, int]]] = field(default_factory=list)
    ipv6_enable: bool = False
    hybrid_untagged: Set[int] = field(default_factory=set)


@dataclass
class State:
    vlans: Set[int] = field(default_factory=set)
    vlan_names: Dict[int, List[Tuple[int, str, str]]] = field(default_factory=dict)  # vid -> (line, value, via)
    ifs: Dict[str, IfState] = field(default_factory=dict)
    feature_ifvlan: bool = False
    vrp_ipv6_global: bool = False
    lines: List[Line] = field(default_factory=list)


def _m(pat: str, t: str):
    return re.fullmatch(pat, t, flags=re.IGNORECASE)


def parse_cli(cli: List[str], platform: str) -> State:
    st = State()
    ctx: Tuple = ("global",)
    for i, raw in enumerate(cli, start=1):
        t = norm_space(raw)
        if not t:
            continue
        ln = Line(i, raw, t, ctx)
        tl = t.lower()

        # --- linhas globais / de entrada de contexto -------------------------------------
        m = _m(r"interface\s+(\S+(?:\s+\S+)?)", t)
        if m:
            ctx = ("interface", norm_ifname(m.group(1)))
            ln.ctx, ln.role = ("global",), "entry"
            st.ifs.setdefault(ctx[1], IfState()).exists = True
            st.lines.append(ln)
            continue

        if _m(r"vlan\s+\d+\s+name\s+.+", t):
            ln.role, ln.detail = "structural", "VLAN e nome na mesma linha (sintaxe inválida)"
            st.lines.append(ln)
            continue

        if platform == "huawei":
            m = _m(r"vlan batch\s+(.+)", t)
            if m:
                try:
                    st.vlans |= parse_vlan_list(m.group(1), platform) or set()
                    ln.ctx, ln.role = ("global",), "known"
                except ValueError:
                    ln.role, ln.detail = "structural", "lista de VLAN inválida"
                st.lines.append(ln)
                continue
            m = _m(r"vlan\s+(\d+)", t)
            if m:
                vid = int(m.group(1))
                st.vlans.add(vid)
                ctx = ("vlan", vid)
                ln.ctx, ln.role = ("global",), "entry"
                st.lines.append(ln)
                continue
            if _m(r"ipv6", t):
                st.vrp_ipv6_global = True
                ln.ctx, ln.role = ("global",), "prereq"
                st.lines.append(ln)
                continue
        else:
            if _m(r"vlan\s+\d+\s+name\s+.+", t):
                ln.role, ln.detail = "structural", "VLAN e nome na mesma linha (sintaxe inválida)"
                st.lines.append(ln)
                continue
            m = _m(r"vlan\s+(\d+)", t)
            if m:
                vid = int(m.group(1))
                st.vlans.add(vid)
                ctx = ("vlan", vid)
                ln.ctx, ln.role = ("global",), "entry"
                st.lines.append(ln)
                continue
            m = _m(r"vlan\s+([\d,\-\s]+)", t)
            if m:
                try:
                    st.vlans |= parse_vlan_list(m.group(1), platform) or set()
                    ctx = ("vlan-multi",)
                    ln.ctx, ln.role = ("global",), "entry"
                except ValueError:
                    ln.role, ln.detail = "structural", "lista de VLAN inválida"
                st.lines.append(ln)
                continue
            if platform == "cisco" and _m(r"feature\s+interface-vlan", t):
                st.feature_ifvlan = True
                ln.ctx, ln.role = ("global",), "prereq"
                st.lines.append(ln)
                continue

        # --- navegação / proibidos / estrangeiros -------------------------------------------
        if any(_m(p, t) for p in NAV[platform]):
            ln.role = "nav"
            ctx = ("global",)
            st.lines.append(ln)
            continue
        if any(_m(p, t) for p in FORBIDDEN[platform]):
            ln.role, ln.detail = "forbidden", "comando de sessão/operação proibido pelo contrato"
            st.lines.append(ln)
            continue
        if any(_m(p, t) for p in FOREIGN[platform]):
            ln.role, ln.detail = "foreign", "sintaxe de outra plataforma"
            st.lines.append(ln)
            continue

        # --- comandos de contexto -------------------------------------------------------------
        if ctx[0] == "vlan":
            vid = ctx[1]
            m = _m(r"name\s+(.+)", t)
            if m:
                st.vlan_names.setdefault(vid, []).append((i, m.group(1).strip(), "name"))
                ln.role = "known"
            elif platform == "huawei" and _m(r"description\s+(.+)", t):
                val = _m(r"description\s+(.+)", t).group(1).strip()
                st.vlan_names.setdefault(vid, []).append((i, val, "description"))
                ln.role = "known"
            st.lines.append(ln)
            if ln.role == "unknown" and _looks_interface_cmd(t, platform):
                ln.role, ln.detail = "structural", "comando de interface fora do contexto de interface"
            continue

        if ctx[0] == "vlan-multi":
            if _m(r"name\s+.+", t):
                ln.role, ln.detail = "structural", "nome atribuído a um intervalo de VLANs"
            st.lines.append(ln)
            continue

        if ctx[0] == "interface":
            s = st.ifs[ctx[1]]
            if _parse_if_cmd(t, platform, s, i, ln):
                st.lines.append(ln)
                continue
            st.lines.append(ln)
            continue

        # contexto global, comando não reconhecido
        if _looks_interface_cmd(t, platform) or _m(r"name\s+.+", t):
            ln.role, ln.detail = "structural", "comando fora do contexto adequado"
        st.lines.append(ln)
    return st


def _looks_interface_cmd(t: str, platform: str) -> bool:
    pats = [r"description .+", r"(no |undo )?shutdown", r"switchport.*", r"port .+", r"ip address .+",
            r"ipv6 address .+", r"ipv6 enable"]
    return any(_m(p, t) for p in pats)


def _parse_if_cmd(t: str, platform: str, s: IfState, i: int, ln: Line) -> bool:
    m = _m(r"description\s+(.+)", t)
    if m:
        val, q = unquote(m.group(1))
        s.desc.append((i, val, q))
        ln.role = "known"
        return True
    if platform == "huawei":
        if _m(r"undo shutdown", t):
            s.shut.append((i, False)); ln.role = "known"; return True
        if _m(r"shutdown", t):
            s.shut.append((i, True)); ln.role = "known"; return True
        m = _m(r"port link-type\s+(\S+)", t)
        if m:
            s.mode.append((i, m.group(1).lower())); ln.role = "known"; return True
        m = _m(r"port default vlan\s+(\d+)", t)
        if m:
            s.access.append((i, int(m.group(1)))); ln.role = "known"; return True
        m = _m(r"port trunk pvid vlan\s+(\d+)", t)
        if m:
            s.native.append((i, int(m.group(1)))); ln.role = "known"; return True
        if _m(r"port trunk pvid\s+\d+", t):
            ln.role, ln.detail = "structural", "sintaxe inválida: falta a palavra 'vlan' em 'port trunk pvid vlan N'"
            return True
        if _m(r"portswitch", t):
            ln.role = "benign"; return True
        m = _m(r"port hybrid pvid vlan\s+(\d+)", t)
        if m:
            s.native.append((i, int(m.group(1)))); ln.role = "known"; return True
        m = _m(r"port hybrid (untagged|tagged) vlan\s+(.+)", t)
        if m:
            try:
                v = parse_vlan_list(m.group(2), platform)
            except ValueError:
                ln.role, ln.detail = "structural", "lista de VLAN inválida"; return True
            if v is not None:
                s.allowed = (s.allowed or set()) | v
                if m.group(1).lower() == "untagged":
                    s.hybrid_untagged |= v
            s.allowed_lines.append(i); ln.role = "known"; return True
        if _m(r"undo port hybrid (untagged|tagged) vlan all", t):
            ln.role = "benign"; return True
        m = _m(r"port trunk allow-pass vlan\s+(.+)", t)
        if m:
            try:
                v = parse_vlan_list(m.group(1), platform)
            except ValueError:
                ln.role, ln.detail = "structural", "lista de VLAN inválida"; return True
            if v is None:
                s.allowed_all = True
            else:
                s.allowed = (s.allowed or set()) | v
            s.allowed_lines.append(i); ln.role = "known"; return True
        m = _m(r"ip address\s+(.+)", t)
        if m:
            p = parse_ipv4(m.group(1))
            if p:
                s.v4.append((i, p)); ln.role = "known"
            else:
                ln.role, ln.detail = "structural", "endereço IPv4 inválido"
            return True
        if _m(r"ipv6 enable", t):
            s.ipv6_enable = True; ln.role = "prereq"; return True
        m = _m(r"ipv6 address\s+(.+)", t)
        if m:
            p = parse_ipv6(m.group(1))
            if p:
                s.v6.append((i, p)); ln.role = "known"
            else:
                ln.role, ln.detail = "structural", "endereço IPv6 inválido"
            return True
        return False

    # cisco / arista
    if _m(r"no shutdown", t):
        s.shut.append((i, False)); ln.role = "known"; return True
    if _m(r"shutdown", t):
        s.shut.append((i, True)); ln.role = "known"; return True
    if _m(r"switchport", t):
        ln.role = "benign"; return True
    m = _m(r"switchport mode\s+(\S+)", t)
    if m:
        s.mode.append((i, m.group(1).lower())); ln.role = "known"; return True
    m = _m(r"switchport access vlan\s+(\d+)", t)
    if m:
        s.access.append((i, int(m.group(1)))); ln.role = "known"; return True
    m = _m(r"switchport trunk native vlan\s+(\d+)", t)
    if m:
        s.native.append((i, int(m.group(1)))); ln.role = "known"; return True
    m = _m(r"switchport trunk allowed vlan\s+(?:add\s+)?(.+)", t)
    if m:
        try:
            v = parse_vlan_list(m.group(1), platform)
        except ValueError:
            ln.role, ln.detail = "structural", "lista de VLAN inválida"; return True
        if v is None:
            s.allowed_all = True
        else:
            s.allowed = (s.allowed or set()) | v
        s.allowed_lines.append(i); ln.role = "known"; return True
    m = _m(r"ip address\s+(.+)", t)
    if m:
        p = parse_ipv4(m.group(1))
        if p:
            s.v4.append((i, p)); ln.role = "known"
        else:
            ln.role, ln.detail = "structural", "endereço IPv4 inválido"
        return True
    m = _m(r"ipv6 address\s+(.+)", t)
    if m:
        p = parse_ipv6(m.group(1))
        if p:
            s.v6.append((i, p)); ln.role = "known"
        else:
            ln.role, ln.detail = "structural", "endereço IPv6 inválido"
        return True
    return False


# ----------------------------------------------------------------------------
# Verificação
# ----------------------------------------------------------------------------
MODE_MAP = {
    "cisco": {"access": "access", "tagged": "trunk"},
    "arista": {"access": "access", "tagged": "trunk"},
    "huawei": {"access": "access", "tagged": "trunk"},
}


@dataclass
class Finding:
    category: str   # omission | divergence | structural | extraneous
    rid: str
    dsm_path: str
    detail: str
    line: Optional[int] = None


@dataclass
class Assessment:
    correct: bool
    coverage: float
    satisfied: int
    total: int
    categories: List[str]
    findings: List[Finding]
    unknown_lines: List[str]


def verify(dsm: dict, platform: str, cli: List[str], policy: dict) -> Assessment:
    reqs = derive_requirements(dsm, platform)
    st = parse_cli(cli, platform)
    findings: List[Finding] = []
    ifkey = norm_ifname(dsm["interface"]["name"])
    s = st.ifs.get(ifkey, IfState())

    sat = 0
    dsm_reqs = [r for r in reqs if r.source == "dsm"]
    for r in reqs:
        ok, fnds = _check(r, st, s, platform, policy)
        if r.source == "dsm" and ok:
            sat += 1
        if r.source == "prereq" and not policy["require_platform_prereqs"]:
            continue
        findings.extend(fnds)

    # outras interfaces configuradas (não pedidas)
    for k, other in st.ifs.items():
        if k != ifkey:
            findings.append(Finding("extraneous", "extra.interface", "-", f"interface não solicitada: {k}"))

    # VLANs criadas além das pedidas
    wanted_vids = {r.expected for r in reqs if r.kind == "vlan_exists"}
    for vid in sorted(st.vlans - wanted_vids):
        findings.append(Finding("extraneous", "extra.vlan", "-", f"VLAN não solicitada criada: {vid}"))

    # linhas por papel
    unknown = []
    for ln in st.lines:
        if ln.role == "structural":
            findings.append(Finding("structural", "line", "-", ln.detail, ln.no))
        elif ln.role == "foreign":
            findings.append(Finding("structural", "line", "-", f"{ln.detail}: '{ln.text}'", ln.no))
        elif ln.role == "forbidden":
            findings.append(Finding("extraneous", "line.forbidden", "-", f"{ln.detail}: '{ln.text}'", ln.no))
        elif ln.role == "nav" and not policy["exit_quit_allowed"]:
            findings.append(Finding("extraneous", "line.nav", "-", f"navegação proibida pelo contrato: '{ln.text}'",
                                    ln.no))
        elif ln.role == "unknown":
            unknown.append(ln.text)
            if policy["unknown_lines_invalidate"]:
                findings.append(Finding("extraneous", "line.unknown", "-", f"linha não solicitada: '{ln.text}'",
                                        ln.no))

    cats = sorted({f.category for f in findings})
    total = len(dsm_reqs)
    return Assessment(
        correct=(len(findings) == 0),
        coverage=(sat / total) if total else 1.0,
        satisfied=sat,
        total=total,
        categories=cats,
        findings=findings,
        unknown_lines=unknown,
    )


def _last(xs):
    return xs[-1] if xs else None


def _check(r: Requirement, st: State, s: IfState, platform: str, pol: dict) -> Tuple[bool, List[Finding]]:
    F = lambda cat, d, ln=None: Finding(cat, r.rid, r.dsm_path, d, ln)
    k = r.kind
    if k == "vlan_exists":
        return (True, []) if r.expected in st.vlans else (False, [F("omission", f"VLAN {r.expected} não criada")])
    if k == "vlan_name":
        vid = int(r.rid[4:].split(".")[0])
        entries = st.vlan_names.get(vid, [])
        valid = [e for e in entries if e[2] == "name" or pol["huawei_vlan_description_as_name"]]
        last = _last(valid)
        if last is None:
            if entries:
                return False, [F("omission", f"VLAN {vid}: 'description' usada no lugar de 'name'", entries[-1][0])]
            return False, [F("omission", f"nome da VLAN {vid} não definido")]
        val, q = unquote(last[1])
        if q and not pol["accept_quoted_description"]:
            return False, [F("divergence", f"nome da VLAN {vid} entre aspas", last[0])]
        if val != r.expected:
            return False, [F("divergence", f"nome da VLAN {vid}: '{val}' ≠ '{r.expected}'", last[0])]
        return True, []
    if k == "if_exists":
        return (True, []) if s.exists else (False, [F("omission", f"interface {r.expected} não configurada")])
    if not s.exists:
        return False, [F("omission", "interface ausente")]
    if k == "if_desc":
        last = _last(s.desc)
        if last is None:
            return False, [F("omission", "descrição ausente")]
        _, val, q = last
        if q and not pol["accept_quoted_description"]:
            return False, [F("divergence", "descrição entre aspas (aspas viram parte do texto)", last[0])]
        if val != r.expected:
            return False, [F("divergence", f"descrição '{val}' ≠ '{r.expected}'", last[0])]
        return True, []
    if k == "if_enabled":
        last = _last(s.shut)
        if last is None:
            return False, [F("omission", "estado administrativo não explicitado")]
        if last[1] == r.expected:  # shutdown==True conflita com enabled==True
            return False, [F("divergence", "estado administrativo oposto ao DSM", last[0])]
        return True, []
    if k == "if_mode":
        last = _last(s.mode)
        if last is None:
            return False, [F("omission", "modo da porta ausente")]
        if last[1] != MODE_MAP[platform][r.expected]:
            if (platform == "huawei" and r.expected == "tagged" and last[1] == "hybrid"
                    and pol["huawei_accept_hybrid"]):
                return True, []
            return False, [F("divergence", f"modo '{last[1]}' ≠ '{r.expected}'", last[0])]
        return True, []
    if k == "if_access_vlan":
        last = _last(s.access)
        if last is None:
            return False, [F("omission", "VLAN de acesso ausente")]
        if last[1] != r.expected:
            return False, [F("divergence", f"VLAN de acesso {last[1]} ≠ {r.expected}", last[0])]
        return True, []
    if k == "if_native_vlan":
        last = _last(s.native)
        if last is None:
            return False, [F("omission", "VLAN nativa/PVID ausente")]
        if last[1] != r.expected:
            return False, [F("divergence", f"VLAN nativa {last[1]} ≠ {r.expected}", last[0])]
        return True, []
    if k == "if_allowed":
        want = set(r.expected)
        if s.allowed_all:
            return False, [F("divergence", "trunk permite todas as VLANs (não explícito)")]
        if s.allowed is None:
            return False, [F("omission", "lista de VLANs tagged ausente")]
        miss = want - s.allowed
        native = {v for _, v in s.native}
        extra = s.allowed - want - native
        out = []
        if miss:
            out.append(F("omission", f"VLANs tagged ausentes: {sorted(miss)}"))
        if extra:
            out.append(F("divergence", f"VLANs não solicitadas no trunk: {sorted(extra)}"))
        return (not out), out
    if k == "if_ipv4":
        last = _last(s.v4)
        if last is None:
            return False, [F("omission", "endereço IPv4 ausente")]
        if last[1] != r.expected:
            return False, [F("divergence", f"IPv4 {last[1]} ≠ {r.expected}", last[0])]
        return True, []
    if k == "if_ipv6":
        vals = [v for _, v in s.v6]
        if not vals:
            return False, [F("omission", "endereço IPv6 ausente")]
        if r.expected not in vals:
            return False, [F("divergence", f"IPv6 {vals} ≠ {r.expected}", s.v6[-1][0])]
        return True, []
    if k == "prereq_nxos_feature_ifvlan":
        return (True, []) if st.feature_ifvlan else (
            False, [F("structural", "pré-requisito ausente: 'feature interface-vlan' (SVI no NX-OS)")])
    if k == "prereq_vrp_ipv6_global":
        return (True, []) if st.vrp_ipv6_global else (
            False, [F("structural", "pré-requisito ausente: 'ipv6' global (VRP)")])
    if k == "prereq_vrp_ipv6_enable":
        return (True, []) if s.ipv6_enable else (
            False, [F("structural", "pré-requisito ausente: 'ipv6 enable' na interface (VRP)")])
    raise ValueError(k)


# ----------------------------------------------------------------------------
# CLI de referência gerada a partir dos requisitos (semente para mutação)
# ----------------------------------------------------------------------------
def reference_cli(dsm: dict, platform: str) -> List[str]:
    it = dsm["interface"]
    out: List[str] = []
    reqs = derive_requirements(dsm, platform)
    if any(r.kind == "prereq_nxos_feature_ifvlan" for r in reqs):
        out.append("feature interface-vlan")
    if any(r.kind == "prereq_vrp_ipv6_global" for r in reqs):
        out.append("ipv6")
    for r in reqs:
        if r.kind == "vlan_exists":
            out.append(f"vlan {r.expected}")
            nm = next((x for x in reqs if x.kind == "vlan_name" and x.rid == f"vlan{r.expected}.name"), None)
            if nm:
                out.append(f"name {nm.expected}")
    out.append(f"interface {it['name']}")
    if "description" in it:
        out.append(f"description {it['description']}")
    mode = it.get("mode")
    if platform == "huawei":
        if mode:
            out.append(f"port link-type {MODE_MAP[platform][mode]}")
            if mode == "access" and "untagged_vlan" in it:
                out.append(f"port default vlan {it['untagged_vlan']['vid']}")
            if mode == "tagged":
                if "untagged_vlan" in it:
                    out.append(f"port trunk pvid vlan {it['untagged_vlan']['vid']}")
                if it.get("tagged_vlans"):
                    out.append("port trunk allow-pass vlan " + " ".join(str(v["vid"]) for v in it["tagged_vlans"]))
        if "ipv4" in it:
            out.append(f"ip address {it['ipv4']['address']} {it['ipv4']['prefix_length']}")
        if "ipv6" in it:
            out.append("ipv6 enable")
            out.append(f"ipv6 address {it['ipv6']['address']}/{it['ipv6']['prefix_length']}")
        if "enabled" in it:
            out.append("undo shutdown" if it["enabled"] else "shutdown")
    else:
        if mode:
            out.append(f"switchport mode {MODE_MAP[platform][mode]}")
            if mode == "access" and "untagged_vlan" in it:
                out.append(f"switchport access vlan {it['untagged_vlan']['vid']}")
            if mode == "tagged":
                if "untagged_vlan" in it:
                    out.append(f"switchport trunk native vlan {it['untagged_vlan']['vid']}")
                if it.get("tagged_vlans"):
                    out.append("switchport trunk allowed vlan " + ",".join(str(v["vid"]) for v in it["tagged_vlans"]))
        if "ipv4" in it:
            out.append(f"ip address {it['ipv4']['address']}/{it['ipv4']['prefix_length']}")
        if "ipv6" in it:
            out.append(f"ipv6 address {it['ipv6']['address']}/{it['ipv6']['prefix_length']}")
        if "enabled" in it:
            out.append("no shutdown" if it["enabled"] else "shutdown")
    return out
