# Política académica de priorización FASE III

def prioridad_fase3(label, criticidad, internet, privilegio):

    categorias_validas = {
        "Benign",
        "FTP-BruteForce",
        "SSH-Bruteforce",
        "DoS attacks-GoldenEye",
        "DoS attacks-Hulk",
        "DoS attacks-SlowHTTPTest",
        "DoS attacks-Slowloris"
    }

    if label not in categorias_validas:
        raise ValueError("Categoría de evento inválida")

    if criticidad not in (0, 1, 2):
        raise ValueError("Criticidad inválida")

    if internet not in (0, 1):
        raise ValueError("Exposición inválida")

    if privilegio not in (0, 1):
        raise ValueError("Privilegio inválido")

    contexto = criticidad + internet + privilegio

    if label == "Benign":
        return "Baja" if contexto <= 1 else "Media"

    if contexto <= 1:
        return "Media"

    if contexto == 2:
        return "Alta"

    return "Crítica"
