"""Aritmética de meses en formato yyyymm."""


def sumar(mes: int, k: int) -> int:
    total = (mes // 100) * 12 + (mes % 100 - 1) + k
    return (total // 12) * 100 + total % 12 + 1


def rango(desde: int, hasta: int) -> list[int]:
    out, m = [], desde
    while m <= hasta:
        out.append(m)
        m = sumar(m, 1)
    return out
