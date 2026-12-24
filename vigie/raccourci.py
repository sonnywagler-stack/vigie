"""Raccourci clavier global ⌃⌥V, sans demander l'accès à l'accessibilité.

macOS n'offre cette possibilité que par Carbon, que PyObjC ne couvre pas.
"""

import ctypes
import sys

_V, _CTRL_ALT = 9, 0x1000 | 0x0800
_garde = {}  # la fonction de rappel doit survivre tant que macOS peut l'appeler


class _Type(ctypes.Structure):
    _fields_ = [("classe", ctypes.c_uint32), ("genre", ctypes.c_uint32)]


class _Identifiant(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("numero", ctypes.c_uint32)]


_Rappel = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


def activer(fonction):
    """Appelle `fonction` à chaque ⌃⌥V. Renvoie faux si une autre app l'a déjà réservé."""
    if "touche" in _garde:
        return True
    try:
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p, _Rappel, ctypes.c_uint32, ctypes.POINTER(_Type),
            ctypes.c_void_p, ctypes.c_void_p]
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32, ctypes.c_uint32, _Identifiant, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        cible = carbon.GetApplicationEventTarget()
        if "rappel" not in _garde:
            def rappel(_suite, _evenement, _donnees):
                fonction()
                return 0
            _garde["rappel"] = _Rappel(rappel)
            genre = _Type(int.from_bytes(b"keyb", "big"), 5)  # raccourci enfoncé
            if carbon.InstallEventHandler(cible, _garde["rappel"], 1, ctypes.byref(genre),
                                          None, None):
                del _garde["rappel"]
                return False
        touche = ctypes.c_void_p()
        if carbon.RegisterEventHotKey(_V, _CTRL_ALT, _Identifiant(int.from_bytes(b"VIGI", "big"), 1),
                                      cible, 0, ctypes.byref(touche)):
            return False
        _garde.update(touche=touche, carbon=carbon)
        return True
    except (OSError, AttributeError) as e:
        print("Raccourci indisponible :", repr(e), file=sys.stderr)
        return False


def desactiver():
    if "touche" in _garde:
        _garde["carbon"].UnregisterEventHotKey(_garde.pop("touche"))
