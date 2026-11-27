import socket
import json
import threading
import sys
import uuid
import time

HOST = '127.0.0.1'
PUERTO_CONEXION = int(sys.argv[1]) if len(sys.argv) > 1 else 9001

topologia = {}
mensajes_vistos = set()
lock = threading.Lock()


def escuchar_topologia(sock):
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
                if linea:
                    msg = json.loads(linea)
                    id_msg = msg.get("id_mensaje")
                    if id_msg in mensajes_vistos:
                        continue
                    mensajes_vistos.add(id_msg)

                    if msg.get("codigo_contenido") == "SYS_HEARTBEAT":
                        origen = msg.get("id_origen")
                        with lock:
                            topologia[origen] = {
                                "nodo": msg.get("puerto_nodo"),
                                "genes": msg.get("genes", []),
                                "info_genes": msg.get("info_genes", {}),
                                "visto": time.time()
                            }
        except Exception:
            break


def mostrar_topologia():
    ahora = time.time()
    print("\n" + "=" * 65)
    print(" TOPOLOGÍA ACTUAL DEL CAMPO DE DATOS ADS")
    print("=" * 65)
    with lock:
        activas = {k: v for k, v in topologia.items() if (ahora - v["visto"]) <= 9.0}
        if not activas:
            print(" (Esperando latidos de células... intenta de nuevo en 3 segundos)")
        else:
            por_nodo = {}
            for cid, info in activas.items():
                por_nodo.setdefault(info["nodo"], []).append((cid, info["info_genes"]))

            for nodo in sorted(por_nodo.keys()):
                print(f"\n [NODO {nodo}]")
                for cid, genes in sorted(por_nodo[nodo]):
                    estado = ", ".join([f"{g}:{det}" for g, det in genes.items()]) if genes else "SIN GENES ACTIVOS (Célula vacía)"
                    print(f"   └── {cid:<18} -> {estado}")
    print("=" * 65 + "\n")


def enviar_comando_admin(sock, destino, accion, gen, archivo=None):
    cmd = {
        "id_mensaje": str(uuid.uuid4()),
        "codigo_contenido": "ADM_CMD",
        "id_origen": "GESTOR_SERVICIOS",
        "destino": destino,
        "accion": accion,
        "gen": gen,
        "archivo": archivo
    }
    sock.sendall((json.dumps(cmd) + "\n").encode('utf-8'))
    print(f"--> Orden '{accion}' (Gen: {gen}) enviada a la célula '{destino}'.")


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((HOST, PUERTO_CONEXION))
    except Exception:
        print(f"No se pudo conectar al Nodo {PUERTO_CONEXION}")
        return

    threading.Thread(target=escuchar_topologia, args=(sock,), daemon=True).start()
    time.sleep(3.5)

    while True:
        print("\n--- MENÚ GESTOR DE SERVICIOS ADS ---")
        print("1. Consultar topología actual (Nodos, Células y Genes activos)")
        print("2. Dar de ALTA un microservicio en una célula")
        print("3. Dar de BAJA un microservicio de una célula")
        print("4. MODIFICAR / Sustituir archivo de microservicio en una célula")
        print("5. Salir")

        opcion = input("Selecciona una opción: ").strip()

        if opcion == "1":
            mostrar_topologia()
        elif opcion == "2":
            mostrar_topologia()
            cel = input("ID de la célula destino (ej. CEL_VACIA): ").strip()
            gen = input("Nombre del servicio/gen (SUM, SUB, MUL, DIV): ").strip().upper()
            arch = input(f"Archivo en carpeta genes/ [Enter para '{gen.lower()}.py']: ").strip()
            enviar_comando_admin(sock, cel, "ALTA", gen, arch if arch else f"{gen.lower()}.py")
        elif opcion == "3":
            mostrar_topologia()
            cel = input("ID de la célula destino: ").strip()
            gen = input("Nombre del gen a retirar (SUM, SUB, MUL, DIV): ").strip().upper()
            enviar_comando_admin(sock, cel, "BAJA", gen)
        elif opcion == "4":
            mostrar_topologia()
            cel = input("ID de la célula destino: ").strip()
            gen = input("Nombre del gen a actualizar (SUM, SUB, MUL, DIV): ").strip().upper()
            arch = input("Nuevo archivo en carpeta genes/ (ej. sum_v2.py): ").strip()
            enviar_comando_admin(sock, cel, "MODIFICAR", gen, arch)
        elif opcion == "5":
            print("Cerrando Gestor de Servicios...")
            sock.close()
            break


if __name__ == "__main__":
    main()