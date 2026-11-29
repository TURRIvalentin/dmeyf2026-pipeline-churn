# Regla para elegir hiperparámetros por tiempo (fijada el 29/11, antes de correr el test)

> **Versión vigente: la 2** (sección "Cambio del 29/11", al final). Los pasos 3 a 5 de abajo son la
> versión 1, que se dejó escrita para que se vea qué cambió.

## Por qué
La bayesiana maximiza solo el AUC de 201908. Su mejor intento usa 942 árboles con learning rate
0,009, y reentrenar E2 con eso (5 semillas y 10 meses) tardaría unos 35 minutos. La regla de la
consigna es de 15 minutos por mes. Además, hay intentos con un AUC apenas menor y la tercera parte
de los árboles.

## Regla
1. **Objetivo:** el mes completo tiene que terminar en menos de **12 minutos en la VM**. Quedan 3 de
   margen sobre los 15.
2. **Presupuesto de E2:** como mucho **6 minutos estimados en la VM**. Cuentan el armado de la
   matriz de entrenamiento, el dataset de LightGBM y el entrenamiento de todas las semillas. Los
   otros 6 minutos cubren el resto del mes y el error de la estimación. El resto del mes (lectura,
   features, E1, E3, E4, drift, salida y reporte) se mide en la simulación.
3. **Estimación:**
   - **Medición en la PC, con 8 hilos** (los mismos que tiene la VM):
     - `t_datos`: el armado de la matriz y del dataset, con una ventana del tamaño de la de E2. Son
       10 meses: 201901–201910.
     - `t_arbol`: el tiempo por árbol de cada candidato, entrenando 100 árboles con una semilla.
   - **Tiempo estimado en la VM:** `(t_datos + t_arbol × árboles × semillas) × 2,0 × 1,15`.
     - **2,0, por la CPU:** los 8 vCPU de la VM son 4 núcleos físicos. Es un factor conservador,
       que se revisa con la medición en la VM.
     - **1,15, por el crecimiento de la base:** en 2019 la base creció de 124 mil a 140 mil
       clientes, y las ventanas de 2020 van a tener más filas.
4. **Elección:** se recorren todos los intentos terminados de la bayesiana, de mayor a menor AUC de
   validación (201908). Se elige **el primero cuyo E2 entra en el presupuesto con 5 semillas**.
5. **Si ninguno entra con 5 semillas**, se repite el paso 4 con **3** semillas para E2 y después con
   **2**. El catálogo (E1) siempre usa las 5. Si tampoco alcanza, se para y se discute una VM más
   grande.
6. **Mismos hiperparámetros para E1 y E2.** Así la comparación entre las dos aísla el efecto de
   reentrenar.
7. **No se usa el test.** La regla solo mira el AUC de validación y tiempos. 201910 entra en la
   medición de tiempo solo como filas de entrenamiento: no se predice ni se evalúa.

## Corte duro en producción
- **Si al minuto 8 del mes E2 todavía no empezó a reentrenar,** usa el último modelo E2 que haya.
  Esto ya estaba así.
- **Si E2 está entrenando y llega al minuto 10 del mes,** el entrenamiento se interrumpe árbol a
  árbol, con un callback de LightGBM. El modelo a medias se descarta.
  - E2 queda como fallida. El mes sale con la siguiente estrategia de `orden_si_falla`: E4 (el
    promedio de E1 y E3) o, si E4 falla, E1.
  - El corte queda en la salida (columna `estrategia`), en la alerta `e2_cortado` y en el reporte.
- Después del minuto 10 quedan la predicción de E3 y E4, la salida, la medición y el reporte, que
  tardan menos de un minuto. El mes nunca llega a 15 minutos.

## Verificación
En la VM se corre la simulación 202001–202006 y se mide el tiempo real de E2. **Si pasa de 6
minutos**, se vuelve a aplicar esta regla con el factor de CPU medido en lugar de 2,0. Los valores
están en `config.toml`, sección `[tiempo]`, y el resultado queda en
`datos/resultados/eleccion.json`.

## Cambio del 29/11 (versión 2), antes de mirar 201910
**Qué pasó con la versión 1.** Se aplicó con los tiempos medidos en la PC:
- Con 5 semillas solo entraba el intento 14: 52 árboles, AUC de validación 0,9294, 0,005 menos que
  el mejor.
- Por el orden de la regla (primero agotar las 5 semillas), se elegía ese intento, aunque con 2
  semillas entraba el intento 19: AUC 0,9328, solo 0,0015 menos que el mejor.

Además, la PC resultó una mala referencia. Con 8 hilos, cada árbol tardaba unas tres veces más que
en la bayesiana con 16. Es una notebook con núcleos rápidos y lentos mezclados, y el factor 2,0 de
CPU era un supuesto sin medir.

**Cambios:**
1. **Orden de la elección.** Entre todas las combinaciones de intento y semillas de E2 (5, 3 o 2)
   que entran en el presupuesto, se elige **la de mayor AUC de validación**. A igual AUC, la de
   **más semillas**. Las semillas bajan la varianza del ensamble, pero no compensan una diferencia
   de AUC como la de arriba.
2. **Dónde se mide.** El paso 02b se corre **en la VM de producción** (`n2d-standard-8`) con
   `factor_vm = 1`, porque la medición ya es en la máquina real. Se mantiene el 1,15 por el
   crecimiento de la base. El presupuesto de 6 minutos y el resto de la regla no cambian.

**Cuándo se hizo.** El cambio se decidió y se escribió **antes de mirar 201910**. El paso 03 de la
versión 1 se interrumpió apenas arrancó, antes de entrenar o predecir: solo llegó a imprimir qué
intento iba a usar. Ningún resultado de test (ni de 201910 ni de otro mes) intervino en el cambio:
solo el AUC de validación (201908) y los tiempos.

## Resultado (versión 2, medido en la VM el 29/11)
- **Velocidad:** la VM (`n2d-standard-8`, AMD EPYC 7B13, 8 vCPU) armó la matriz y el dataset en 9 s
  (24 s en la PC). Entrenó a 0,31 s por árbol el intento 39 (0,87 s en la PC con 8 hilos): es
  ~2,8 veces más rápida. El factor 2,0 supuesto en la versión 1 estaba errado, y para el lado
  contrario.
- **Elegido: intento 35.** AUC de validación 0,93387, 0,0004 menos que el mejor. 681 árboles,
  **2 semillas para E2**, ~5,4 minutos estimados en la VM. El catálogo (E1) usa las 5 semillas.

| Intento | AUC val. | Árboles | s/árbol (VM) | min VM, 5 sem. | 3 sem. | 2 sem. |
|---|---|---|---|---|---|---|
| 39 | 0,93429 | 942 | 0,308 | 28,0 | 16,8 | 11,3 |
| 42 | 0,93411 | 894 | 0,326 | 28,1 | 16,9 | 11,3 |
| 36 | 0,93403 | 815 | 0,203 | 16,0 | 9,7 | 6,5 |
| 41 | 0,93393 | 852 | 0,325 | 26,8 | 16,1 | 10,8 |
| 40 | 0,93391 | 695 | 0,280 | 18,8 | 11,4 | 7,6 |
| **35** | **0,93387** | **681** | **0,199** | 13,1 | 8,0 | **5,4** |

El detalle está en `datos/resultados/eleccion.json` y `eleccion_tiempos.csv`. La versión 1 (PC)
quedó en `eleccion_v1_pc.json`.
