
import os
import json
import math
import sqlite3
import threading

from pathlib import Path
from datetime import datetime

import paho.mqtt.client as mqtt

from flask import Flask, request, jsonify
from flask_cors import CORS


app = Flask(__name__)
CORS(app)


# =====================================
# CONFIGURAÇÃO DO BANCO SQLITE
# =====================================

# Na nuvem, DB_PATH deverá apontar para o disco persistente.
BANCO = Path(
    os.getenv(
        "DB_PATH",
        str(Path(__file__).resolve().parent / "estacao.db")
    )
)


def conectar():
    conn = sqlite3.connect(BANCO, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# =====================================
# VALIDAÇÃO E ARMAZENAMENTO
# =====================================

CAMPOS_NUMERICOS = [
    "temperatura",
    "umidade",
    "pressao",
    "qualidade_ar",
    "luminosidade",
    "pluviometria"
]


def validar_dados(dados):

    if not isinstance(dados, dict):
        return "Dados inválidos"

    for campo in CAMPOS_NUMERICOS:
        valor = dados.get(campo)

        if (
            not isinstance(valor, (int, float))
            or isinstance(valor, bool)
            or not math.isfinite(valor)
        ):
            return f"Valor inválido: {campo}"

    for campo in ["qualidade_ar", "luminosidade"]:
        if not isinstance(dados[campo], int) or isinstance(dados[campo], bool):
            return f"{campo} deve ser um número inteiro"

    return None


def salvar_medicao(dados):

    erro = validar_dados(dados)

    if erro:
        raise ValueError(erro)

    with conectar() as conn:

        estacao = conn.execute("""
            SELECT id_estacao
            FROM estacao
            ORDER BY id_estacao
            LIMIT 1
        """).fetchone()

        if estacao is None:
            raise ValueError("Nenhuma estação cadastrada")

        conn.execute("""
            INSERT INTO leitura (
                id_estacao,
                temperatura,
                umidade,
                pressao,
                qualidade_ar,
                luminosidade,
                pluviometria,
                data_hora
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            estacao["id_estacao"],
            dados["temperatura"],
            dados["umidade"],
            dados["pressao"],
            dados["qualidade_ar"],
            dados["luminosidade"],
            dados["pluviometria"],
            datetime.now().isoformat(timespec="seconds")
        ))


# =====================================
# RECEBIMENTO MQTT
# =====================================

MQTT_HOST = os.getenv("MQTT_HOST")
MQTT_PORT = int(os.getenv("MQTT_PORT", "8883"))
MQTT_USER = os.getenv("MQTT_USER")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")

MQTT_TOPICO = os.getenv(
    "MQTT_TOPIC",
    "estacao/telemetria"
)

cliente_mqtt = None
mqtt_iniciado = False
mqtt_lock = threading.Lock()


def ao_conectar(client, userdata, flags, reason_code, properties):

    if reason_code.is_failure:
        print("Erro ao conectar ao MQTT:", reason_code)
        return

    print("Conectado ao broker MQTT!")

    client.subscribe(MQTT_TOPICO)

    print("Inscrito no tópico:", MQTT_TOPICO)


def ao_receber_mensagem(client, userdata, mensagem):

    print("MENSAGEM MQTT RECEBIDA!")
    print("Tópico:", mensagem.topic)

    try:
        conteudo = mensagem.payload.decode("utf-8")
        print("Payload recebido:", conteudo)

        dados = json.loads(conteudo)

        salvar_medicao(dados)

        print("Medição MQTT armazenada:", dados)

    except Exception as erro:
        print("ERRO AO PROCESSAR MENSAGEM MQTT:", repr(erro))



def iniciar_mqtt():

    global cliente_mqtt, mqtt_iniciado

    with mqtt_lock:

        if mqtt_iniciado:
            return

        if not MQTT_HOST:
            print("MQTT não configurado. Aguardando configuração.")
            return

        cliente = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="estacao-meteorologica-backend"
        )

        cliente.on_connect = ao_conectar
        cliente.on_message = ao_receber_mensagem

        if MQTT_USER:
            cliente.username_pw_set(
                MQTT_USER,
                MQTT_PASSWORD
            )

        # TLS para conexão segura com broker na porta 8883.
        cliente.tls_set()

        try:
            print("Tentando conectar ao broker MQTT...")
            resultado = cliente.connect(
                MQTT_HOST,
                MQTT_PORT,
                keepalive=60
            )

            print("Resultado da conexão:", resultado)

            cliente.loop_start()

            cliente_mqtt = cliente
            mqtt_iniciado = True

            print("Serviço MQTT iniciado!")

        except Exception as erro:
            print("Não foi possível conectar ao MQTT:", erro)


# =====================================
# ROTA POST - TESTE HTTP ANTIGO
# =====================================

@app.route("/dados", methods=["POST"])
def receber_dados():

    dados = request.get_json(silent=True)

    try:
        salvar_medicao(dados)

        return jsonify({
            "mensagem": "Medição armazenada com sucesso!"
        }), 201

    except ValueError as erro:
        return jsonify({"erro": str(erro)}), 400

    except sqlite3.Error:
        return jsonify({
            "erro": "Erro ao armazenar medição"
        }), 500


# =====================================
# CONSULTAR ÚLTIMA MEDIÇÃO
# =====================================

@app.route("/dados", methods=["GET"])
def consultar_dados():

    with conectar() as conn:
        dado = conn.execute("""
            SELECT * FROM leitura
            ORDER BY id_leitura DESC
            LIMIT 1
        """).fetchone()

    return jsonify(dict(dado) if dado else {})


# =====================================
# CONSULTAR HISTÓRICO
# =====================================

@app.route("/historico", methods=["GET"])
def historico():

    with conectar() as conn:
        dados = conn.execute("""
            SELECT * FROM leitura
            ORDER BY id_leitura DESC
            LIMIT 100
        """).fetchall()

    return jsonify([dict(d) for d in dados])


# =====================================
# INICIALIZAÇÃO DO MQTT
# =====================================

# Executa também quando o Gunicorn importar o app.
iniciar_mqtt()


# =====================================
# EXECUÇÃO LOCAL
# =====================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False
    )
