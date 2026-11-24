"""Execução de CLIs no laboratório (Nexus 9000v e cEOS) e verificação do estado resultante contra o DSM.

Cada comando é enviado sozinho e a leitura espera o prompt voltar, para atribuir as recusas linha a linha.
O estado é lido em JSON (`| json`) e comparado campo a campo com o DSM do cenário (oráculo de execução)."""
import json, re, time, paramiko

HOSTS = {"cisco": "clab-jisa-nxos01", "arista": "clab-jisa-arista01"}
PROMPT = re.compile(rb"(nxos01|arista01)(\([^)\r\n]*\))?#\s?$")
ERR = re.compile(r"(% ?Invalid|% Incomplete|% Ambiguous|% Error|% Unrecognized|^ERROR|Error:|not supported|"
                 r"Invalid (command|input|range|value|interface)|% Cannot|% Not allowed)", re.I | re.M)


class Dev:
    def __init__(self, vendor):
        self.vendor = vendor
        self.c = paramiko.SSHClient(); self.c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        self.c.connect(HOSTS[vendor], username="admin", password="admin", look_for_keys=False,
                       allow_agent=False, timeout=30)
        self.sh = self.c.invoke_shell(width=500, height=0)
        self.read(10)
        if vendor == "arista":
            self.cmd("enable")
        self.cmd("terminal length 0")

    def read(self, timeout):
        buf, t0 = b"", time.time()
        while time.time() - t0 < timeout:
            if self.sh.recv_ready():
                buf += self.sh.recv(1 << 16)
                if PROMPT.search(buf):
                    time.sleep(0.05)
                    if not self.sh.recv_ready():
                        return buf.decode(errors="replace"), True
            else:
                time.sleep(0.05)
        return buf.decode(errors="replace"), False

    def cmd(self, line, timeout=30):
        self.sh.send(line + "\n")
        out, ok = self.read(timeout)
        if not ok:  # prompt interativo ou travamento: aborta a linha
            self.sh.send("\x03"); time.sleep(0.5); out2, _ = self.read(5); out += out2 + "\n[TIMEOUT]"
        return out

    def json(self, line):
        out = self.cmd(line + " | json")
        i = out.find("{")
        if i < 0:
            return None
        try:
            return json.JSONDecoder().raw_decode(out[i:])[0]
        except ValueError:
            return None

    def reset(self):
        if self.vendor == "cisco":
            out = self.cmd("rollback running-config checkpoint base", timeout=180)
            assert "Rollback completed successfully" in out, out[-500:]
        else:
            out = self.cmd("configure replace flash:base.cfg", timeout=120)
            assert not ERR.search(out), out[-500:]

    def apply(self, cli):
        """Aplica a CLI em modo de configuração; devolve [(linha, aceita, mensagem)] e o log bruto."""
        log = [self.cmd("configure terminal")]
        res = []
        for line in cli:
            out = self.cmd(line)
            log.append(out)
            body = out.split("\n", 1)[1] if "\n" in out else ""
            m = ERR.search(body) or (re.search(r"\[TIMEOUT\]", body))
            res.append((line, m is None, m.group(0) if m else ""))
        log.append(self.cmd("end"))
        return res, "".join(log)

    def close(self):
        self.c.close()


def vset(s):
    out = set()
    for part in str(s).replace(" ", "").split(","):
        if not part or part.lower() in ("none", "all"):
            if part.lower() == "all":
                out |= set(range(1, 4095))
            continue
        a, _, b = part.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def dsm_vlans(it):
    vl = []
    if "vlan" in it:
        vl.append(it["vlan"])
    if "untagged_vlan" in it:
        vl.append(it["untagged_vlan"])
    for v in it.get("tagged_vlans", []):
        if v["vid"] not in [x["vid"] for x in vl]:
            vl.append(v)
    return vl


def row(d, *path):
    for p in path:
        if isinstance(d, list):
            d = d[0] if d else None
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    if isinstance(d, list):
        d = d[0] if d else None
    return d


def check_state(dev, it):
    """Lê o estado e devolve {requisito: bool} com o mesmo nome dos requisitos do verificador, e o estado bruto."""
    ifn, raw, ok = it["name"], {}, {}
    for v in dsm_vlans(it):
        vid = v["vid"]
        if dev.vendor == "cisco":
            j = dev.json(f"show vlan id {vid}"); raw[f"vlan{vid}"] = j
            name = row(j, "TABLE_vlanbriefid", "ROW_vlanbriefid", "vlanshowbr-vlanname")
        else:
            j = dev.json(f"show vlan {vid}"); raw[f"vlan{vid}"] = j
            name = row(j, "vlans", str(vid), "name")
        ok[f"vlan{vid}.exists"] = name is not None
        ok[f"vlan{vid}.name"] = name == v["name"]
    svi = ifn.lower().startswith("vlan")
    if dev.vendor == "cisco":
        j = dev.json(f"show interface {ifn}"); raw["if"] = j
        r = row(j, "TABLE_interface", "ROW_interface") or {}
        rc = dev.cmd(f"show running-config interface {ifn}"); raw["if_run"] = rc
        exists = bool(r)
        desc = r.get("svi_desc" if svi else "desc")
        if svi:
            enabled = exists and bool(re.search(r"^\s+no shutdown\s*$", rc, re.M))
        else:
            enabled = r.get("admin_state") == "up"
        if not svi:
            sw = row(dev.json(f"show interface {ifn} switchport"), "TABLE_interface", "ROW_interface") or {}
            raw["sw"] = sw
            mode = "trunk" if re.search(r"switchport mode trunk", rc) else (
                "access" if sw.get("switchport") == "Enabled" else "routed")
            acc, nat, allowed = sw.get("access_vlan"), sw.get("native_vlan"), sw.get("trunk_vlans")
        else:
            ip4 = row(dev.json(f"show ip interface {ifn}"), "TABLE_intf", "ROW_intf") or {}
            v4 = (ip4.get("prefix"), int(ip4["masklen"])) if ip4.get("prefix") else None
            ip6 = row(dev.json(f"show ipv6 interface {ifn}"), "TABLE_intf", "ROW_intf") or {}
            a6 = ip6.get("TABLE_addr", {}).get("ROW_addr", []) if ip6 else []
            a6 = [a6] if isinstance(a6, dict) else a6
            v6 = [x["addr"].lower() for x in a6]
            raw["ip4"], raw["ip6"] = ip4, ip6
    else:
        j = dev.json(f"show interfaces {ifn}"); raw["if"] = j
        r = row(j, "interfaces", ifn) or {}
        exists = bool(r)
        desc = r.get("description")
        enabled = exists and r.get("interfaceStatus") != "disabled"
        if not svi:
            sw = row(dev.json(f"show interfaces {ifn} switchport"), "switchports", ifn) or {}
            raw["sw"] = sw
            si = sw.get("switchportInfo", {})
            mode = si.get("mode") if sw.get("enabled") else "routed"
            acc, nat, allowed = si.get("accessVlanId"), si.get("trunkingNativeVlanId"), si.get("trunkAllowedVlans")
        else:
            p = row(r, "interfaceAddress", "primaryIp") or {}
            v4 = (p["address"], int(p["maskLen"])) if p.get("address") not in (None, "0.0.0.0") else None
            j6 = dev.json(f"show ipv6 interface {ifn}"); raw["ip6"] = j6
            r6 = row(j6, "interfaces", ifn) or {}
            v6 = [f'{a["address"]}/{a["subnet"].split("/")[1]}'.lower() for a in r6.get("addresses", [])
                  if "address" in a and "subnet" in a]
    ok["if.exists"] = exists
    if "description" in it:
        ok["if.description"] = desc == it["description"]
    if "enabled" in it:
        ok["if.enabled"] = enabled == bool(it["enabled"])
    if "mode" in it:
        want = "trunk" if it["mode"] == "tagged" else "access"
        ok["if.mode"] = mode == want
        if it["mode"] == "access":
            ok["if.untagged_vlan"] = str(acc) == str(it["untagged_vlan"]["vid"])
        else:
            ok["if.untagged_vlan"] = str(nat) == str(it["untagged_vlan"]["vid"])
            ok["if.tagged_vlans"] = vset(allowed) == {v["vid"] for v in it["tagged_vlans"]}
            raw["allowed"] = allowed
    if "ipv4" in it:
        ok["if.ipv4"] = v4 == (it["ipv4"]["address"], it["ipv4"]["prefix_length"])
    if "ipv6" in it:
        ok["if.ipv6"] = f'{it["ipv6"]["address"]}/{it["ipv6"]["prefix_length"]}'.lower() in v6
    return ok, raw
