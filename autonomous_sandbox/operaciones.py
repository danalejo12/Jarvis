def sumar(a, b):
    return a + b

def multiplicar(a, b):
    return a * b

def dividir(a, b):
    if a == 0:
        raise ValueError("No se puede dividir por cero")
    return a / b
