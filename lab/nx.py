"""Envia comandos a um Nexus do laboratório por SSH (shell interativo) e imprime a saída.
Uso: python3 nx.py <host> <arquivo de comandos | -c "cmd1;cmd2">"""
import sys, time, paramiko

def run(host, cmds, user="admin", pw="admin", wait=1.2):
    c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(host, username=user, password=pw, look_for_keys=False, allow_agent=False, timeout=30)
    sh = c.invoke_shell(width=250); time.sleep(2); sh.recv(65535)
    sh.send("terminal length 0\n"); time.sleep(1); sh.recv(65535)
    out = []
    for cmd in cmds:
        sh.send(cmd + "\n"); time.sleep(wait)
        buf = b""
        while sh.recv_ready():
            buf += sh.recv(65535); time.sleep(0.3)
        out.append(buf.decode(errors="replace"))
    c.close()
    return "".join(out)

if __name__ == "__main__":
    host = sys.argv[1]
    if sys.argv[2] == "-c":
        cmds = [x.strip() for x in sys.argv[3].split(";")]
    else:
        cmds = [l.rstrip("\n") for l in open(sys.argv[2]) if l.strip() and not l.startswith("#")]
    print(run(host, cmds))
