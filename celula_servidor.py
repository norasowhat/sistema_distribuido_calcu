import socket
import json
import sys
import uuid
import time
import threading
import importlib.util
import os
import subprocess

HOST = '127.0.0.1'

PUERTO_NODO = int(sys.argv[1]) if len(sys.argv) > 1 else 9001
SERVICIO_INICIAL = sys.argv[2].upper() if len(sys.argv) > 2 else "NONE"
ID_CELULA = sys.argv[3] if len(sys.argv) > 3 else f"CEL_{uuid.uuid4().hex[:4].upper()}"

MIN_INSTANCIAS = {
    "SUM": 4,
    "SUB": 3,
    "MUL": 2,
    "DIV": 2
}

TIMEOUT_LATIDO = 8.0

genes_activos = {}
lock_genes = threading.Lock()
mensajes_vistos = set()

vecinos_vivos = {}
lock_vecinos = threading.Lock()
ultimo_clonado = {}


def cargar_gen_desde_disco(nombre_gen, archivo_py=None):
    nombre_gen = nombre_gen.upper()
    if not archivo_py:
        archivo_py = f"{nombre_gen.lower()}.py"
    ruta = os.path.join("info_celulas", archivo_py)

    if not os.path.exists(ruta):
        print(f"[{ID_CELULA}] Error: Microservicio no encontrado en {ruta}")
        return False

    try:
        spec = importlib.util.spec_from_file_location(f"gen_{nombre_gen}_{uuid.uuid4().hex[:4]}", ruta)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)

        if not hasattr(modulo, "ejecutar"):
            print(f"[{ID_CELULA}] Error: {ruta} no tiene función ejecutar()")
            return False

        with lock_genes:
            genes_activos[nombre_gen] = {
                "modulo": modulo,
                "archivo": archivo_py,
                "version": getattr(modulo, "VERSION", "1.0")
            }
        print(f"[{ID_CELULA}] Gen '{nombre_gen}' ({archivo_py} v{genes_activos[nombre_gen]['version']}) cargado en memoria.")
        return True
    except Exception as e:
        print(f"[{ID_CELULA}] Error cargando gen {nombre_gen}: {e}")
        return False


def descargar_gen(nombre_gen):
    nombre_gen = nombre_gen.upper()
    with lock_genes:
        if nombre_gen in genes_activos:
            del genes_activos[nombre_gen]
            print(f"[{ID_CELULA}] Gen '{nombre_gen}' descargado de memoria.")
            return True
    return False


def emitir_latidos(sock):
    while True:
        try:
            with lock_genes:
                lista_genes = list(genes_activos.keys())
                info_genes = {k: f"{v['archivo']}(v{v['version']})" for k, v in genes_activos.items()}

            with lock_vecinos:
                vecinos_vivos[ID_CELULA] = {
                    "nodo": PUERTO_NODO,
                    "genes": lista_genes,
                    "info_genes": info_genes,
                    "ultimo_latido": time.time()
                }

            latido = {
                "id_mensaje": str(uuid.uuid4()),
                "codigo_contenido": "SYS_HEARTBEAT",
                "id_origen": ID_CELULA,
                "puerto_nodo": PUERTO_NODO,
                "genes": lista_genes,
                "info_genes": info_genes
            }
            sock.sendall((json.dumps(latido) + "\n").encode('utf-8'))
        except Exception:
            break
        time.sleep(3)


def vigilante_autorrecuperacion():
    time.sleep(5)
    while True:
        time.sleep(4)
        ahora = time.time()

        with lock_vecinos:
            caidas = [cid for cid, data in vecinos_vivos.items() if (ahora - data["ultimo_latido"]) > TIMEOUT_LATIDO]
            for cid in caidas:
                print(f"[{ID_CELULA}] Detección de falla: célula {cid} perdió conexión.")
                del vecinos_vivos[cid]

            with lock_genes:
                mis_servicios = list(genes_activos.keys())

            for srv in mis_servicios:
                min_requerido = MIN_INSTANCIAS.get(srv, 2)
                instancias_activas = sorted([
                    cid for cid, data in vecinos_vivos.items() if srv in data["genes"]
                ])
                conteo = len(instancias_activas)

                if 0 < conteo < min_requerido:
                    if instancias_activas[0] == ID_CELULA:
                        if (ahora - ultimo_clonado.get(srv, 0)) > 12.0:
                            ultimo_clonado[srv] = ahora
                            nuevo_id = f"CLON_{srv}_{uuid.uuid4().hex[:4].upper()}"
                            print(f"[{ID_CELULA}] AUTORRECUPERACIÓN: {srv} en {conteo}/{min_requerido}. Clonando {nuevo_id} en Nodo {PUERTO_NODO}...")
                            CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
                            subprocess.Popen(
                                ["python", "celula_servidor.py", str(PUERTO_NODO), srv, nuevo_id],
                                creationflags=CREATE_NO_WINDOW
                            )


def main():
    if SERVICIO_INICIAL != "NONE":
        cargar_gen_desde_disco(SERVICIO_INICIAL)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((HOST, PUERTO_NODO))
    except Exception:
        return

    threading.Thread(target=emitir_latidos, args=(sock,), daemon=True).start()
    threading.Thread(target=vigilante_autorrecuperacion, daemon=True).start()

    buffer = ""
    while True:
        try:
            datos = sock.recv(1024).decode('utf-8')
            if not datos:
                break
            buffer += datos
            while "\n" in buffer:
                linea, buffer = buffer.split("\n", 1)
                linea = linea.strip()
                if not linea:
                    continue

                msg = json.loads(linea)
                id_msg = msg.get("id_mensaje")
                if id_msg in mensajes_vistos:
                    continue
                mensajes_vistos.add(id_msg)

                cod = msg.get("codigo_contenido", "")

                if cod == "SYS_HEARTBEAT":
                    origen = msg.get("id_origen")
                    with lock_vecinos:
                        vecinos_vivos[origen] = {
                            "nodo": msg.get("puerto_nodo"),
                            "genes": msg.get("genes", []),
                            "info_genes": msg.get("info_genes", {}),
                            "ultimo_latido": time.time()
                        }

                elif cod == "ADM_CMD" and msg.get("destino") == ID_CELULA:
                    accion = msg.get("accion")
                    gen = msg.get("gen", "").upper()
                    archivo = msg.get("archivo")

                    if accion == "ALTA" or accion == "MODIFICAR":
                        cargar_gen_desde_disco(gen, archivo)
                    elif accion == "BAJA":
                        descargar_gen(gen)

                    with lock_genes:
                        lista_genes = list(genes_activos.keys())
                        info_genes = {k: f"{v['archivo']}(v{v['version']})" for k, v in genes_activos.items()}
                    resp_adm = {
                        "id_mensaje": str(uuid.uuid4()),
                        "codigo_contenido": "SYS_HEARTBEAT",
                        "id_origen": ID_CELULA,
                        "puerto_nodo": PUERTO_NODO,
                        "genes": lista_genes,
                        "info_genes": info_genes
                    }
                    sock.sendall((json.dumps(resp_adm) + "\n").encode('utf-8'))

                elif cod.endswith("_PET"):
                    servicio_req = cod.replace("_PET", "")
                    with lock_genes:
                        gen_obj = genes_activos.get(servicio_req)

                    if gen_obj:
                        folio = msg.get("folio")
                        huella_actual = list(msg.get("huella", []))
                        huella_actual.append(f"{ID_CELULA}(v{gen_obj['version']})")

                        paquete_ack = {
                            "id_mensaje": str(uuid.uuid4()),
                            "folio": folio,
                            "codigo_contenido": f"{servicio_req}_ACK",
                            "id_origen": ID_CELULA,
                            "huella": huella_actual
                        }
                        sock.sendall((json.dumps(paquete_ack) + "\n").encode('utf-8'))

                        num1 = float(msg.get("num1", 0))
                        num2 = float(msg.get("num2", 0))
                        res = gen_obj["modulo"].ejecutar(num1, num2)

                        respuesta = {
                            "id_mensaje": str(uuid.uuid4()),
                            "folio": folio,
                            "id_solicitud": id_msg,
                            "codigo_contenido": f"{servicio_req}_RES",
                            "id_origen": f"{ID_CELULA}[v{gen_obj['version']}]",
                            "huella": huella_actual,
                            "expresion": f"{num1} {servicio_req} {num2}",
                            "resultado": res
                        }
                        sock.sendall((json.dumps(respuesta) + "\n").encode('utf-8'))

        except Exception:
            break

if __name__ == "__main__":
    main()