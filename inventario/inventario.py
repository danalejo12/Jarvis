import pandas as pd
import json
import matplotlib.pyplot as plt


def leer_productos(ruta_csv):
    df = pd.read_csv(ruta_csv)
    return df


def calcular_total_por_categoria(df):
    df['total'] = df['cantidad'] * df['precio']
    return df.groupby('categoría')['total'].sum()


def guardar_resumen(resumen, ruta_json):
    with open(ruta_json, 'w') as f:
        json.dump(resumen.to_dict(), f)


def generar_grafico(resumen, ruta_png):
    resumen.plot(kind='bar')
    plt.title('Totales por categoría')
    plt.xlabel('Categoría')
    plt.ylabel('Total')
    plt.savefig(ruta_png)


# Cambios para cargar el DataFrame directamente
productos_df = leer_productos(r'C:\Users\velas\JARVIS\productos.csv')
print(productos_df.head())