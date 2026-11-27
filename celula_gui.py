import socket
import json
import threading
import sys
import uuid
import random
from datetime import datetime
import tkinter as tk
from tkinter import messagebox

HOST = '127.0.0.1'

PUERTO_NODO = int(sys.argv[1]) if len(sys.argv) > 1 else 9001
ID_GUI = sys.argv[2] if len(sys.argv) > 2 else "GUI_1"

COD_CONTENIDO = {
    '+': "SUM_PET",
    '-': "SUB_PET",
    '*': "MUL_PET",
    '/': "DIV_PET"
}

MIN_ACK_POR_SERVICIO = {
    "SUM_PET": 3,
    "SUB_PET": 2,
    "MUL_PET": 1,
    "DIV_PET": 1
}

class CelulaGUI:
    def __init__(self, root):
        self.root = root
        self.root.title(f"Calculadora ADS - {ID_GUI} (Nodo {PUERTO_NODO})")
        self.root.resizable(False, False)
        self.root.configure(bg="#FFEC8E")

        self.mensajes_vistos = set()
        self.eventos = {}

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.sock.connect((HOST, PUERTO_NODO))
        except Exception:
            messagebox.showerror("Error", f"No se pudo conectar al Nodo {PUERTO_NODO}")

        self.texto_pantalla = tk.StringVar()
        self.pantalla = tk.Entry(root, textvariable=self.texto_pantalla, font=('Arial', 20), bd=10, bg="powder blue", justify='right')
        self.pantalla.grid(row=0, column=0, columnspan=4, padx=5, pady=5)

        btn_clear = tk.Button(root, text="Limpiar", width=23, height=1, font=('Arial', 10, 'bold'), bg="#FF8080", command=self.limpiar_pantalla)
        btn_clear.grid(row=1, column=0, columnspan=4, padx=2, pady=2)

        botones = [
            ['7', '8', '9', '/'],
            ['4', '5', '6', '*'],
            ['1', '2', '3', '-'],
            ['0', '.', '=', '+']
        ]

        for fila_idx, fila in enumerate(botones):
            for col_idx, texto in enumerate(fila):
                btn = tk.Button(root, text=texto, width=5, height=2, font=('Arial', 14), command=lambda t=texto: self.presionar_boton(t))
                btn.grid(row=fila_idx + 2, column=col_idx, padx=2, pady=2)
                btn.configure(bg="#C6C954", activebackground="#667436")

        lbl_hist = tk.Label(root, text="Bitácora de Eventos Propios (Folio / ACK / Huella):", bg="#FFEC8E", font=('Arial', 10, 'bold'))
        lbl_hist.grid(row=6, column=0, columnspan=4, pady=(5, 0))

        self.txt_historial = tk.Text(root, height=10, width=52, font=('Consolas', 8))
        self.txt_historial.grid(row=7, column=0, columnspan=4, padx=5, pady=5)

        threading.Thread(target=self.escuchar_campo_datos, daemon=True).start()

    def presionar_boton(self, valor):
        if valor == '=':
            self.enviar_solicitud()
        else:
            self.texto_pantalla.set(self.texto_pantalla.get() + str(valor))

    def limpiar_pantalla(self):
        self.texto_pantalla.set("")

    def log(self, texto):
        self.txt_historial.insert(tk.END, texto + "\n")
        self.txt_historial.see(tk.END)

    def enviar_solicitud(self):
        expresion = self.texto_pantalla.get()
        operador = None
        for op in ['+', '-', '*', '/']:
            if op in expresion:
                operador = op
                break

        if not operador:
            messagebox.showerror("Error", "Expresión inválida")
            return

        try:
            partes = expresion.split(operador)
            num1 = float(partes[0])
            num2 = float(partes[1])
        except Exception:
            messagebox.showerror("Error", "Números mal formulados")
            return

        timestamp = datetime.now().strftime("%H%M%S%f")[:-3]
        num_random = random.randint(1000, 9999)
        folio = f"FOL-{timestamp}-{num_random}"

        codigo_req = COD_CONTENIDO[operador]
        min_ack_req = MIN_ACK_POR_SERVICIO.get(codigo_req, 1)

        self.eventos[folio] = {
            "acks": set(),
            "min_ack": min_ack_req,
            "validado": False,
            "resuelto": False,
            "respuesta_pendiente": None
        }

        peticion = {
            "id_mensaje": str(uuid.uuid4()),
            "folio": folio,
            "codigo_contenido": codigo_req,
            "id_origen": ID_GUI,
            "huella": [ID_GUI],
            "num1": num1,
            "num2": num2
        }

        try:
            self.sock.sendall((json.dumps(peticion) + "\n").encode('utf-8'))
            self.texto_pantalla.set("")
            self.log(f"[INICIO] {folio} | {codigo_req} ({num1} {operador} {num2})")
        except Exception:
            messagebox.showerror("Error", "Error al enviar al Campo de Datos")

    def mostrar_resultado_final(self, folio, msg):
        ruta = " -> ".join(msg.get("huella", []))
        self.log(f"[FIN] {folio} | {msg['expresion']} = {msg['resultado']}")
        self.log(f"      Atendido por: {msg['id_origen']} | Huella: {ruta}\n")

    def escuchar_campo_datos(self):
        buffer = ""
        while True:
            try:
                datos = self.sock.recv(1024).decode('utf-8')
                if not datos:
                    break
                buffer += datos
                while "\n" in buffer:
                    linea, buffer = buffer.split("\n", 1)
                    linea = linea.strip()
                    if linea:
                        msg = json.loads(linea)
                        id_msg = msg.get("id_mensaje")
                        if id_msg in self.mensajes_vistos:
                            continue
                        self.mensajes_vistos.add(id_msg)

                        folio = msg.get("folio")
                        if folio not in self.eventos:
                            continue

                        evento = self.eventos[folio]
                        cod = msg.get("codigo_contenido", "")

                        if cod.endswith("_ACK"):
                            emisor_ack = msg.get("id_origen")
                            evento["acks"].add(emisor_ack)
                            total_acks = len(evento["acks"])
                            min_req = evento["min_ack"]
                            self.log(f"  [ACK] {folio} confirmado por {emisor_ack} ({total_acks}/{min_req})")

                            if total_acks >= min_req and not evento["validado"]:
                                evento["validado"] = True
                                self.log(f"  [VALIDADO] {folio} alcanzó Min. # de ACK ({min_req})")
                                if evento["respuesta_pendiente"] and not evento["resuelto"]:
                                    evento["resuelto"] = True
                                    self.mostrar_resultado_final(folio, evento["respuesta_pendiente"])

                        elif cod.endswith("_RES"):
                            if evento["resuelto"]:
                                continue
                            if evento["validado"]:
                                evento["resuelto"] = True
                                self.mostrar_resultado_final(folio, msg)
                            else:
                                if not evento["respuesta_pendiente"]:
                                    evento["respuesta_pendiente"] = msg
            except Exception:
                break

if __name__ == "__main__":
    root = tk.Tk()
    app = CelulaGUI(root)
    root.mainloop()