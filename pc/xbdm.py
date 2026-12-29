"""XBDM (port 730), sans ecriture en memoire : une connexion, aucun nouvel essai, arret au premier silence.

L'ecriture en memoire est a part : XbdmOrdre, dans zone.py.
"""
import socket, struct


class Refused(Exception):
    pass


def symbol(path, name):
    d = open(path, "rb").read()
    if d[:6] != b"\x7fELF\x01\x02":
        raise Refused(f"{path} : pas un ELF PowerPC 32 bits")
    off, n = struct.unpack(">I", d[32:36])[0], struct.unpack(">H", d[48:50])[0]
    s = [struct.unpack(">10I", d[off + 40 * i:off + 40 * i + 40]) for i in range(n)]
    for t in s:
        if t[1] == 2:
            text = s[t[6]][4]
            for i in range(t[4], t[4] + t[5], 16):
                a, value = struct.unpack(">II", d[i:i + 8])
                if d[text + a:text + a + len(name) + 1] == name.encode() + b"\0":
                    return value
    raise Refused(f"{path} : pas de {name}")


class Xbdm:
    def __init__(self, host, port=730, wait=10):
        self.s = socket.create_connection((host, port), wait)
        self.s.settimeout(wait)
        self.f = self.s.makefile("rb")
        try:
            self.expect(self.line(), "201")
        except BaseException:
            self.cut()
            raise

    def line(self):
        l = self.f.readline(4096)
        if not l.endswith(b"\n"):
            raise OSError("connexion fermee")
        return l.decode("latin-1").rstrip()

    def exactly(self, n):
        b = self.f.read(n)
        if len(b) != n:
            raise OSError("connexion fermee")
        return b

    @staticmethod
    def expect(reply, code):
        if not reply.startswith(code):
            raise Refused("XBDM : " + reply)
        return reply

    def ask(self, command, code):
        self.s.sendall(command.encode("latin-1") + b"\r\n")
        return self.expect(self.line(), code)

    def read(self, addr, n):
        self.ask(f"getmemex addr=0x{addr:08X} length=0x{n:X}", "203")
        out = b""
        while True:
            k = int.from_bytes(self.exactly(2), "little")
            out += self.exactly(k & 0x7FFF)
            if k & 0x8000 or len(out) > n:
                break
        if len(out) != n:
            raise Refused(f"memoire illisible a 0x{addr:08X}")
        return out

    def lines(self, command):
        self.ask(command, "202")
        out = []
        while (l := self.line()) != ".":
            out.append(l)
            if len(out) > 2000:
                raise Refused(f"{command} : reponse sans fin")
        return out

    def getfile(self, path, most=1 << 20):
        self.ask(f'getfile name="{path}"', "203")
        n = struct.unpack("<I", self.exactly(4))[0]
        if n > most:
            self.cut()      # le reste arriverait quand meme
            raise Refused(f"{path} : {n} octets, taille inattendue")
        return self.exactly(n)

    def mkdir(self, path):
        self.ask(f'mkdir name="{path}"', "200")

    def sendfile(self, path, data):
        """cree ou remplace, puis relit"""
        self.ask(f'sendfile name="{path}" length=0x{len(data):X}', "204")
        self.s.sendall(data)
        self.expect(self.line(), "200")
        if self.getfile(path) != data:
            raise Refused(f"{path} : different a la relecture")

    def close(self):
        """fin normale ; apres un silence ou une coupure, appeler cut() : ne plus rien envoyer"""
        if self.f.closed:
            return
        try:
            self.ask("bye", "200")
        except (OSError, Refused):
            pass
        self.cut()

    def cut(self):
        self.f.close()
        self.s.close()
