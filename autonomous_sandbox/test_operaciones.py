import pytest
from operaciones import sumar, multiplicar, dividir

def test_sumar():
    assert sumar(2, 3) == 5

def test_multiplicar():
    assert multiplicar(4, 5) == 20

def test_dividir():
    assert dividir(10, 2) == 5
