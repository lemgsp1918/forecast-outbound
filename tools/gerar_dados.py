#!/usr/bin/env python3
"""Gera o dados.json do Forecast do Outbound a partir de leituras do Azure DevOps.

Uso: python tools/gerar_dados.py entrada.json [--dados dados.json] [--saida dados.json]

O que é decisão do time (capacidade por especialidade, feriados, especialidade de cada pessoa) fica em
tools/forecast.json. O cálculo do forecast é feito pela página. Nada é gravado se alguma validação falhar.

entrada.json (caminhos relativos à pasta do próprio entrada.json):
{
  "agora": "2026-12-22T20:10:00-03:00",
  "ids": [ids da consulta de Demands],
  "itens": ["lote1.txt", ...],        saída bruta de wit_work_item get_batch
  "iteracoes": "iteracoes.txt",       saída bruta de work list_iterations ou list_team_iterations
  "capacidades": ["cap1.txt", ...],   saídas brutas de work get_team_capacity, dos times e sprints com capacidade
  "ocultar": ["Nome de cliente"]      termos trocados por [cliente] nos títulos (opcional)
}
Sem "capacidades", as ausências do dados.json anterior são mantidas e o relatório avisa.
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime, timedelta, timezone

BRT = timezone(timedelta(hours=-3))
PASTA = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(PASTA, "forecast.json"), encoding="utf-8"))
ESPECIALIDADES = ["AR", "Backend", "Frontend", "ABAP", "QA"]
CAB_CAPACIDADE = {"AR": "AR (h)", "Backend": "Back (h)", "Frontend": "Front (h)", "ABAP": "Abap (h)", "QA": "QA (h)"}
# coluna usada pela página -> campo no Azure DevOps
CAMPOS = {
    "ID": "System.Id",
    "Work Item Type": "System.WorkItemType",
    "Title": "System.Title",
    "State": "System.State",
    "Area Path": "System.AreaPath",
    "Iteration Path": "System.IterationPath",
    "Parent": "System.Parent",
    "Ordem de Planejamento": "Custom.OrdemdePlanejamento",
    "Esforço funcional a realizar": "Custom.6dc06488-ee61-4de0-8c68-7a79f76f779b",
    "Macro Back": "Custom.MacroBack",
    "Macro Front": "Custom.MacroFront",
    "Macro ABAP": "Custom.EstimativaMacro",
    "Macro QA": "Custom.MacroQA",
    "Start Date": "Microsoft.VSTS.Scheduling.StartDate",
    "Cliente": "Custom.Cliente",
    "Decisão Produto": "Custom.3cba7fad-1398-4f87-9d7a-a3ebccafaa0c",
    "Impedimento": "Custom.Impedimento",
    "Motivo do Impedimento": "Custom.MotivodoImpediento",
    "Closed Date": "Microsoft.VSTS.Common.ClosedDate",
}
COLUNAS = list(CAMPOS) + ["Assigned To", "Activity"]  # as duas últimas a página exige, mas não usa: vão vazias
DATAS = {"Start Date", "Closed Date"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
GENERICAS = {"brasil", "comercio", "servico", "servicos", "sistemas", "industria", "distribuidora", "reforma", "tributaria",
             "melhoria", "projeto", "solucoes", "produtos", "ltda", "minas", "santos", "bonito", "linhas"}


class Erro(Exception):
    pass


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def ler_json(caminho, abre):
    """Lê a saída bruta de uma ferramenta MCP, ignorando as linhas de aviso antes e depois do JSON."""
    texto = open(caminho, encoding="utf-8").read()
    if re.match(r'\s*\[\s*\{\s*"type":\s*"text"', texto):  # na nuvem a saída vem embrulhada em blocos de texto
        texto = "\n".join(p.get("text", "") for p in json.loads(texto))
    m = re.search("^" + re.escape(abre), texto, re.M)
    if not m:
        raise Erro(f"{caminho}: formato inesperado")
    return json.JSONDecoder().raw_decode(texto[m.start():])[0]


def data_br(iso):
    """Data no fuso de São Paulo, como aparece na tela do Azure DevOps."""
    if not iso:
        return ""
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(BRT).strftime("%d/%m/%Y")


def dia(iso):
    return date.fromisoformat(iso[:10])


def ocultador(termos):
    termos = sorted({t for t in termos if t}, key=len, reverse=True)
    if not termos:
        return lambda s: s
    padrao = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(t) for t in termos) + r")(?!\w)", re.I)
    return lambda s: re.sub(r"\[\[cliente\]\]", "[cliente]", padrao.sub("[cliente]", s))


def demandas(itens, ocultar):
    internas = {norm(c) for c in CFG["categorias_internas"]}
    linhas = []
    for i in sorted(itens):
        f, linha = itens[i], {}
        cliente = str(f.get(CAMPOS["Cliente"]) or "").strip()
        do_cliente = bool(cliente) and norm(cliente) not in internas
        # além da lista, esconde no título as palavras do nome do cliente da própria demanda
        proprias = [p for p in re.findall(r"\w{3,}", cliente) if norm(p) not in GENERICAS] if do_cliente else []
        limpar = ocultador(list(ocultar) + proprias)
        for col, campo in CAMPOS.items():
            v = f.get(campo)
            if v is None:
                v = ""
            elif isinstance(v, bool):
                v = int(v)
            elif isinstance(v, float) and v == int(v):
                v = int(v)
            v = str(v).strip()
            if col in DATAS:
                v = data_br(v)
            elif col == "Cliente":
                v = "[cliente]" if do_cliente else v
            elif col in ("Title", "Motivo do Impedimento"):
                v = EMAIL.sub("[e-mail]", limpar(re.sub(r"\s+", " ", v)))
            linha[col] = v
        linha.update({"Assigned To": "", "Activity": ""})
        linhas.append(linha)
    return linhas


def calendario(bruto):
    raiz, achadas = CFG["calendario"]["caminho"] + "\\", {}

    def andar(o):
        if isinstance(o, list):
            for x in o:
                andar(x)
        elif isinstance(o, dict):
            caminho = str(o.get("path", "")).lstrip("\\").replace("\\Iteration\\", "\\", 1)
            at = o.get("attributes") or {}
            if caminho.startswith(raiz) and at.get("startDate") and at.get("finishDate"):
                achadas[o["name"].strip()] = (dia(at["startDate"]), dia(at["finishDate"]))
            andar(o.get("children"))

    andar(bruto)
    primeira = CFG["calendario"]["primeira_sprint"]
    if primeira not in achadas:
        raise Erro(f"calendário: não encontrei a sprint {primeira}")
    linhas = []
    for nome, (ini, fim) in sorted(achadas.items(), key=lambda x: x[1]):
        if ini < achadas[primeira][0]:
            continue
        cap = {**CFG["capacidade_padrao"], **CFG["capacidade_por_sprint"].get(nome, {})}
        linhas.append({"Sprint": nome, "Data início": ini.strftime("%d/%m/%Y"), "Data fim": fim.strftime("%d/%m/%Y"),
                       "Roadmap": CFG["roadmap_por_sprint"].get(nome, CFG["roadmap_padrao"]),
                       **{CAB_CAPACIDADE[e]: str(cap[e]) for e in ESPECIALIDADES}, "Observações": ""})
    return linhas


def ausencias(brutos):
    """Folgas por especialidade, sem identificar pessoas. Cada pessoa conta uma vez por dia, mesmo em vários times."""
    feriados = {date.fromisoformat(d) for d in CFG["feriados"]}
    util = lambda d: d.weekday() < 5 and d not in feriados
    vistos, por_dia, sem = set(), {}, set()
    for bruto in brutos:
        for p in bruto["teamMembers"]:
            nome = p["teamMember"]["displayName"].strip()
            esp = CFG["pessoas"].get(nome)
            for o in p.get("daysOff") or []:
                d, fim = dia(o["start"]), dia(o["end"])
                while d <= fim:
                    if util(d):
                        if not esp:
                            sem.add(nome)
                        elif (nome, d) not in vistos:
                            vistos.add((nome, d))
                            por_dia[esp, d] = por_dia.get((esp, d), 0) + 1
                    d += timedelta(days=1)
    linhas = []
    for esp in ESPECIALIDADES:
        for d in sorted(x for e, x in por_dia if e == esp):
            n, ant = por_dia[esp, d], d - timedelta(days=1)
            while not util(ant):
                ant -= timedelta(days=1)
            ult = linhas[-1] if linhas else None
            if ult and ult["Activity"] == esp and ult["Pessoas"] == n and ult["Fim"] == ant.isoformat():
                ult["Fim"] = d.isoformat()
            else:
                linhas.append({"Activity": esp, "Início": d.isoformat(), "Fim": d.isoformat(), "Pessoas": n})
    return linhas, sorted(sem)


def data_pt(s):
    return datetime.strptime(s, "%d/%m/%Y").date()


def validar(novo, antes=None):
    """Usada aqui e pela tarefa que publica no GitHub."""
    texto = json.dumps(novo, ensure_ascii=False)
    if EMAIL.search(texto):
        raise Erro("há e-mail em dados.json")
    quando = datetime.fromisoformat(novo["atualizado_em"])
    ds, cal = novo["demandas"], novo["calendario"]
    if not ds or any(set(d) != set(COLUNAS) for d in ds):
        raise Erro("demandas vazias ou com colunas diferentes do esperado")
    if len({d["ID"] for d in ds}) != len(ds):
        raise Erro("demanda repetida")
    internas = {norm(c) for c in CFG["categorias_internas"]} | {"", "[cliente]"}
    if any(norm(d["Cliente"]) not in internas for d in ds):
        raise Erro("há nome de cliente na coluna Cliente")
    fim_anterior = None
    for s in cal:
        ini, fim = data_pt(s["Data início"]), data_pt(s["Data fim"])
        if fim < ini or (fim_anterior and ini <= fim_anterior):
            raise Erro(f"calendário: datas inválidas ou sobrepostas em {s['Sprint']}")
        fim_anterior = fim
    if not cal or fim_anterior < quando.date():
        raise Erro("o calendário não cobre a data de hoje")
    for a in novo["ausencias"]:
        if set(a) != {"Activity", "Início", "Fim", "Pessoas"} or a["Activity"] not in ESPECIALIDADES:
            raise Erro("ausência em formato inesperado")
    if antes and len(ds) < 0.9 * len(antes["demandas"]):
        raise Erro(f"só {len(ds)} demandas; antes eram {len(antes['demandas'])}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("entrada")
    ap.add_argument("--dados", default=os.path.join(PASTA, "..", "dados.json"))
    ap.add_argument("--saida")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    ent = json.load(open(a.entrada, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(a.entrada))
    antes = json.load(open(a.dados, encoding="utf-8")) if os.path.exists(a.dados) else None
    agora = datetime.fromisoformat(ent["agora"]).astimezone(BRT)

    itens = {}
    for n in ent["itens"]:
        itens.update({w["id"]: w["fields"] for w in ler_json(os.path.join(base, n), "[")})
    if set(itens) != set(ent["ids"]):
        raise Erro(f"IDs que faltam ou sobram nos lotes: {sorted(set(itens) ^ set(ent['ids']))[:20]}")
    if any(f.get("System.WorkItemType") != "Demand" or f.get("System.AreaPath") != CFG["area"] for f in itens.values()):
        raise Erro("há item que não é Demand da área esperada")

    pendencias, sem = [], []
    if "capacidades" in ent:
        folgas, sem = ausencias([ler_json(os.path.join(base, n), "{") for n in ent["capacidades"]])
    else:
        folgas = antes["ausencias"] if antes else []
        pendencias.append("ausências")
    novo = {
        "atualizado_em": agora.isoformat(timespec="seconds"),
        "demandas": demandas(itens, ent.get("ocultar", [])),
        "calendario": calendario(ler_json(os.path.join(base, ent["iteracoes"]), "[")),
        "ausencias": folgas,
        "feriados": CFG["feriados"],
        "nao_atualizados": pendencias,
    }
    validar(novo, antes)
    saida = a.saida or a.dados
    with open(saida + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        json.dump(novo, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(saida + ".tmp", saida)

    velhos = {d["ID"]: d for d in antes["demandas"]} if antes else {}
    ids = {d["ID"] for d in novo["demandas"]}
    print(json.dumps({
        "atualizado_em": novo["atualizado_em"], "demandas": len(ids),
        "novas": sorted(ids - set(velhos), key=int) if antes else "primeira execução",
        "sairam": sorted(set(velhos) - ids, key=int),
        "mudaram_de_estado": {d["ID"]: [velhos[d["ID"]]["State"], d["State"]] for d in novo["demandas"]
                              if d["ID"] in velhos and velhos[d["ID"]]["State"] != d["State"]},
        "ultima_sprint": novo["calendario"][-1]["Sprint"], "ausencias": folgas,
        "folgas_sem_especialidade": sem, "nao_atualizados": pendencias}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    try:
        main()
    except Erro as e:
        sys.exit(f"ERRO: {e}")
