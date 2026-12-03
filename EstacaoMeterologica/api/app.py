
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


# =====================================
# CONFIGURAÇÃO FLASK
# =====================================

app = Flask(__name__)
CORS(app)


# =====================================
# CONFIGURAÇÃO DO BANCO SQLITE
# =====================================

BANCO = Path(
    os.getenv(
        "DB_PATH",
        str(Path(__file__).resolve().parent / "estacao.db")
    )
)


def conectar():
    conn = sqlite3.connect(str(BANCO), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# =====================================
# VALIDAÇÃO DOS DADOS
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
        return "O JSON recebido não é um objeto válido."

    for campo in CAMPOS_NUMERICOS:

        valor = dados.get(campo)

        if (
            not isinstance(valor, (int, float))
            or isinstance(valor, bool)
            or not math.isfinite(valor)
        ):
            return f"Valor inválido ou ausente: {campo}"

    for campo in ["qualidade_ar", "luminosidade"]:

        if (
            not isinstance(dados[campo], int)
            or isinstance(dados[campo], bool)
        ):
            return f"{campo} deve ser um número inteiro."

    return None


# =====================================
# SALVAR MEDIÇÃO NO SQLITE
# =====================================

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
            raise ValueError("Nenhuma estação cadastrada no banco.")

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

    print("MEDIÇÃO SALVA NO SQLITE!", flush=True)


# =====================================
# CONFIGURAÇÃO MQTT
# =====================================

MQTT_HOST = os.getenv("MQTT_HOST")
MQTT_PORT = int(os.getenv("MQTT_PORT", "8883"))
MQTT_USER = os.getenv("MQTT_USER")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD")

MQTT_TOPICO = os.getenv(
    "MQTT_TOPIC",
    "estacao/telemetria"
)

MQTT_CLIENT_ID = "estacao-meteorologica-backend"

cliente_mqtt = None
mqtt_lock = threading.Lock()


# =====================================
# CALLBACK: CONEXÃO MQTT
# =====================================

def ao_conectar(
    client,
    userdata,
    flags,
    reason_code,
    properties
):

    print(
        "CALLBACK DE CONEXÃO EXECUTADO!",
        flush=True
    )

    print(
        "Resultado da conexão MQTT:",
        reason_code,
        flush=True
    )

    if reason_code.is_failure:

        print(
            "FALHA NA CONEXÃO MQTT:",
            reason_code,
            flush=True
        )

        return

    print(
        "CONECTADO AO BROKER MQTT!",
        flush=True
    )

    resultado, mid = client.subscribe(
        MQTT_TOPICO,
        qos=0
    )

    print(
        f"Solicitação de inscrição enviada. "
        f"Tópico: {MQTT_TOPICO} | "
        f"Resultado: {resultado} | MID: {mid}",
        flush=True
    )

    if resultado != mqtt.MQTT_ERR_SUCCESS:

        print(
            "ERRO AO SOLICITAR INSCRIÇÃO NO TÓPICO!",
            flush=True
        )


# =====================================
# CALLBACK: CONFIRMAÇÃO DA INSCRIÇÃO
# =====================================

def ao_inscrever(
    client,
    userdata,
    mid,
    reason_code_list,
    properties
):

    print(
        "CONFIRMAÇÃO DA INSCRIÇÃO MQTT!",
        flush=True
    )

    print(
        "MID:",
        mid,
        "| Resultado:",
        reason_code_list,
        flush=True
    )


# =====================================
# CALLBACK: RECEBIMENTO DE MENSAGENS
# =====================================

def ao_receber_mensagem(
    client,
    userdata,
    mensagem
):

    print(
        "===================================",
        flush=True
    )

    print(
        "MENSAGEM MQTT RECEBIDA!",
        flush=True
    )

    print(
        "TÓPICO:",
        mensagem.topic,
        flush=True
    )

    try:

        conteudo = mensagem.payload.decode("utf-8")

        print(
            "PAYLOAD RECEBIDO:",
            conteudo,
            flush=True
        )

        dados = json.loads(conteudo)

        salvar_medicao(dados)

        print(
            "MEDIÇÃO MQTT ARMAZENADA COM SUCESSO!",
            flush=True
        )

    except json.JSONDecodeError as erro:

        print(
            "ERRO: JSON INVÁLIDO:",
            repr(erro),
            flush=True
        )

    except ValueError as erro:

        print(
            "ERRO NA VALIDAÇÃO:",
            str(erro),
            flush=True
        )

    except Exception as erro:

        print(
            "ERRO AO PROCESSAR MENSAGEM MQTT:",
            repr(erro),
            flush=True
        )

    print(
        "===================================",
        flush=True
    )


# =====================================
# CALLBACK: DESCONEXÃO
# =====================================

def ao_desconectar(
    client,
    userdata,
    disconnect_flags,
    reason_code,
    properties
):

    print(
        "MQTT DESCONECTADO!",
        flush=True
    )

    print(
        "Motivo:",
        reason_code,
        flush=True
    )


# =====================================
# CALLBACK: FALHA DE CONEXÃO
# =====================================

def ao_falhar_conexao(client, userdata):

    print(
        "FALHA AO ESTABELECER CONEXÃO COM O BROKER MQTT!",
        flush=True
    )


# =====================================
# INICIALIZAÇÃO DO MQTT
# =====================================

def iniciar_mqtt():

    global cliente_mqtt

    with mqtt_lock:

        if cliente_mqtt is not None:
            print(
                "Cliente MQTT já foi inicializado.",
                flush=True
            )
            return

        if not MQTT_HOST:

            print(
                "ERRO: MQTT_HOST não configurado no Render.",
                flush=True
            )

            return

        if not MQTT_USER or not MQTT_PASSWORD:

            print(
                "ERRO: credenciais MQTT não configuradas.",
                flush=True
            )

            return

        try:

            print(
                "===================================",
                flush=True
            )

            print(
                "INICIANDO SERVIÇO MQTT...",
                flush=True
            )

            print(
                "Broker:",
                MQTT_HOST,
                flush=True
            )

            print(
                "Porta:",
                MQTT_PORT,
                flush=True
            )

            print(
                "Tópico:",
                MQTT_TOPICO,
                flush=True
            )

            cliente = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=MQTT_CLIENT_ID,
                protocol=mqtt.MQTTv311
            )

            # Configuração dos callbacks

            cliente.on_connect = ao_conectar
            cliente.on_subscribe = ao_inscrever
            cliente.on_message = ao_receber_mensagem
            cliente.on_disconnect = ao_desconectar
            cliente.on_connect_fail = ao_falhar_conexao

            # Credenciais

            cliente.username_pw_set(
                MQTT_USER,
                MQTT_PASSWORD
            )

            # Segurança TLS

            cliente.tls_set()

            # Reconexão automática

            cliente.reconnect_delay_set(
                min_delay=1,
                max_delay=30
            )

            print(
                "Tentando conectar ao broker...",
                flush=True
            )

            resultado = cliente.connect(
                MQTT_HOST,
                MQTT_PORT,
                keepalive=60
            )

            print(
                "Resultado inicial da conexão:",
                resultado,
                flush=True
            )

            # Inicia o processamento de rede MQTT

            cliente_mqtt = cliente

            cliente.loop_start()

            print(
                "Loop MQTT iniciado. Aguardando confirmação do broker...",
                flush=True
            )

            print(
                "===================================",
                flush=True
            )

        except Exception as erro:

            cliente_mqtt = None

            print(
                "ERRO AO INICIAR MQTT:",
                repr(erro),
                flush=True
            )


# =====================================
# ROTA POST - RECEBIMENTO HTTP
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

        return jsonify({
            "erro": str(erro)
        }), 400

    except sqlite3.Error as erro:

        print(
            "ERRO SQLITE:",
            repr(erro),
            flush=True
        )

        return jsonify({
            "erro": "Erro ao armazenar medição."
        }), 500


# =====================================
# ROTA GET - ÚLTIMA MEDIÇÃO
# =====================================

@app.route("/dados", methods=["GET"])
def consultar_dados():

    with conectar() as conn:

        dado = conn.execute("""
            SELECT *
            FROM leitura
            ORDER BY id_leitura DESC
            LIMIT 1
        """).fetchone()

    return jsonify(dict(dado) if dado else {})


# =====================================
# ROTA GET - HISTÓRICO
# =====================================

@app.route("/historico", methods=["GET"])
def historico():

    with conectar() as conn:

        dados = conn.execute("""
            SELECT *
            FROM leitura
            ORDER BY id_leitura DESC
            LIMIT 100
        """).fetchall()

    return jsonify([
        dict(dado) for dado in dados
    ])


# =====================================
# INICIALIZAÇÃO DO SERVIÇO
# =====================================

# O Gunicorn importa este arquivo ao iniciar o serviço.
# Assim, o cliente MQTT é inicializado junto com o Flask.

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
