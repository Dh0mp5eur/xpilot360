"""Lance les fonctions t_* d'un fichier de test ; chacune recoit son dossier temporaire et son port."""
import shutil, sys, tempfile, traceback
from concurrent.futures import ThreadPoolExecutor


def lancer(espace, port, ensemble=4):
    tests = [(k, v) for k, v in espace.items() if k.startswith("t_")]

    def un(i):
        dossier = tempfile.mkdtemp(prefix="xpilot-test-")
        try:
            tests[i][1](dossier, port + i)
        except BaseException:
            return traceback.format_exc()[-1200:]
        finally:
            shutil.rmtree(dossier)

    with ThreadPoolExecutor(ensemble) as ex:
        res = list(ex.map(un, range(len(tests))))
    for (k, _), e in zip(tests, res):
        print("OK   " if not e else "ECHEC", k, e or "")
    sys.exit(any(res))
