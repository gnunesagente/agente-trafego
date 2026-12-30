"""Banco SQLite: conversas dos WhatsApps, ações do agente e aprendizados."""
import json
import os
import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS mensagens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wa_id TEXT UNIQUE,
    empresa TEXT,                 -- RENAN | GNUNES
    contato TEXT,                 -- número do cliente
    nome TEXT,                    -- nome do perfil do cliente
    direcao TEXT,                 -- cliente | empresa
    tipo TEXT,
    texto TEXT,
    referral TEXT,                -- JSON: anúncio de clique para WhatsApp (se veio de anúncio)
    quando TEXT                   -- AAAA-MM-DD HH:MM (horário de Brasília)
);
CREATE INDEX IF NOT EXISTS ix_msg_quando ON mensagens(quando);
CREATE TABLE IF NOT EXISTS acoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT, empresa TEXT, plataforma TEXT, tipo TEXT, detalhe TEXT, resultado TEXT,
    criado_em TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS aprendizados (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT, tema TEXT, texto TEXT,
    criado_em TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS relatorios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    data TEXT, texto TEXT, enviado INTEGER DEFAULT 0,
    criado_em TEXT DEFAULT (datetime('now','localtime'))
);
"""


@contextmanager
def conn():
    os.makedirs(os.path.dirname(config.DB_PATH) or ".", exist_ok=True)
    c = sqlite3.connect(config.DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init():
    with conn() as c:
        c.executescript(SCHEMA)


def rows(sql, params=()):
    with conn() as c:
        return [dict(r) for r in c.execute(sql, params).fetchall()]


def execute(sql, params=()):
    with conn() as c:
        return c.execute(sql, params).lastrowid


def salvar_mensagem(m: dict) -> bool:
    try:
        execute("""INSERT INTO mensagens (wa_id, empresa, contato, nome, direcao, tipo, texto, referral, quando)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (m["wa_id"], m["empresa"], m["contato"], m.get("nome"), m["direcao"], m["tipo"], m.get("texto"),
                 json.dumps(m["referral"], ensure_ascii=False) if m.get("referral") else None, m["quando"]))
        return True
    except sqlite3.IntegrityError:
        return False


def registrar_acao(data, empresa, plataforma, tipo, detalhe, resultado):
    execute("INSERT INTO acoes (data, empresa, plataforma, tipo, detalhe, resultado) VALUES (?,?,?,?,?,?)",
            (data, empresa, plataforma, tipo, json.dumps(detalhe, ensure_ascii=False), json.dumps(resultado, ensure_ascii=False)))


def acoes_de(data, empresa=None):
    sql, p = "SELECT * FROM acoes WHERE data=?", [data]
    if empresa:
        sql += " AND empresa=?"; p.append(empresa)
    return rows(sql, p)
