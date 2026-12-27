#!/usr/bin/env python3
"""Gera o dados.json do Forecast do Outbound a partir de leituras do Azure DevOps.

Uso: python tools/gerar_dados.py entrada.json [--dados dados.json] [--saida dados.json]

Capacidade e férias vêm da Capacity dos times: a Activity de cada pessoa define a especialidade. Os valores de reserva, em
tools/forecast.json, só valem para a especialidade sem ninguém classificado naquela sprint. O cálculo do forecast é feito pela página. Nada é gravado se alguma validação falhar.

entrada.json (caminhos relativos à pasta do próprio entrada.json):
{
  "agora": "2026-12-22T20:10:00-03:00",
  "ids": [ids da consulta de Demands],
  "itens": ["lote1.txt", ...],        saída bruta de wit_work_item get_batch
  "iteracoes": "iteracoes.txt",       saída bruta de work list_iterations ou list_team_iterations
  "capacidades": [{"time": "Arquitetura - Outbound Cloud Product", "sprint": "Arq VOUT 26.12.2", "inicio": "2026-12-16",
                   "fim": "2026-12-31", "arquivo": "cap1.txt"}, ...],   saídas brutas de work get_team_capacity, uma por time e
                                      sprint, mesmo vazia; as datas são as da sprint no time e a ligam à do calendário;
                                      "time" liga nomes como Development à especialidade (atividades_por_time)
  "ocultar": ["Nome de cliente"]      termos trocados por [cliente] nos títulos (opcional)
}
Sem "capacidades", a capacidade e as ausências do dados.json anterior são mantidas e o relatório avisa.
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
# histórico: a última leitura de cada dia anterior, só com o que o cálculo usa (sem títulos nem clientes); a página recalcula as datas
HISTORICO_LEITURAS = 15
HISTORICO_DEMANDA = ["ID", "State", "Ordem de Planejamento", "Esforço funcional a realizar", "Macro Back", "Macro Front", "Macro ABAP",
                     "Macro QA", "Start Date", "Decisão Produto", "Impedimento"]
HISTORICO_SPRINT = ["Sprint", "Data início", "Data fim", *CAB_CAPACIDADE.values()]
ENCERRADAS = {"Concluída", "Concluído", "Closed", "Done", "Removed", "Removido"}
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


def sprints_calendario(bruto):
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
    return sorted(((n, i, f) for n, (i, f) in achadas.items() if i >= achadas[primeira][0]), key=lambda x: x[1])


def semana(ini, fim):
    """Dias de segunda a sexta, inclusive feriados."""
    return [d for d in (ini + timedelta(days=n) for n in range((fim - ini).days + 1)) if d.weekday() < 5]


def ligar_sprints(brutos, sprints, hoje):
    """[(sprint do calendário, time, Capacity)]: de cada time, a sprint com mais dias úteis em comum. Os números não servem,
    porque os times dividem os meses de formas diferentes. Uma sprint por time, para não somar a mesma pessoa duas vezes."""
    por_time, ligadas = {}, []
    for time, ini, fim, bruto in brutos:
        por_time.setdefault(time, []).append((ini, fim, bruto))
    for nome, ini, fim in sprints:
        if fim < hoje:
            continue
        for time, dele in por_time.items():
            comuns, _, bruto = max(((len(semana(max(ini, i), min(fim, f))), -i.toordinal(), b) for i, f, b in dele), key=lambda x: x[:2])
            if comuns:
                ligadas.append((nome, time, bruto))
    return ligadas


def ler_capacities(brutos, sprints, hoje):
    """Horas por dia de cada pessoa por sprint e especialidade, folgas de cada pessoa e o que ficou sem classificar."""
    por_atividade = {norm(a): e for e, nomes in CFG["atividades"].items() for a in nomes}
    horas, folgas, sem = {}, {}, {}
    for destino, time, bruto in ligar_sprints(brutos, sprints, hoje):
        do_time = {norm(a): e for a, e in CFG.get("atividades_por_time", {}).get(time, {}).items()}
        for p in bruto["teamMembers"]:
            nome = p["teamMember"]["displayName"].strip()
            for a in p.get("activities") or []:
                h, esp = a.get("capacityPerDay") or 0, por_atividade.get(norm(a.get("name"))) or do_time.get(norm(a.get("name")))
                if h and esp:
                    pessoas = horas.setdefault((destino, esp), {})
                    pessoas[nome] = pessoas.get(nome, 0) + h
                elif h:
                    sem.setdefault(destino, set()).add(f"{nome} ({a.get('name') or 'vazia'})")
    for *_, bruto in brutos:  # as folgas valem pelas datas, em qualquer sprint do time
        for p in bruto["teamMembers"]:
            nome = p["teamMember"]["displayName"].strip()
            for o in p.get("daysOff") or []:
                folgas.setdefault(nome, set()).update(semana(dia(o["start"]), dia(o["end"])))
    return horas, folgas, {k: sorted(v) for k, v in sem.items()}


def linha_sprint(nome, ini, fim, total, da_capacity):
    reserva = [e for e in ESPECIALIDADES if e not in da_capacity]
    obs = [f"Capacity: {', '.join(da_capacity)}"] if da_capacity else []
    obs += [f"Reserva: {', '.join(reserva)}"] if reserva else []
    return {"Sprint": nome, "Data início": ini.strftime("%d/%m/%Y"), "Data fim": fim.strftime("%d/%m/%Y"),
            "Roadmap": CFG["roadmap_por_sprint"].get(nome, CFG["roadmap_padrao"]),
            **{CAB_CAPACIDADE[e]: f"{round(total[e], 4):g}" for e in ESPECIALIDADES}, "Observações": " · ".join(obs)}


def calendario(sprints, horas):
    linhas = []
    for nome, ini, fim in sprints:
        total = {**CFG["capacidade_reserva"], **CFG["reserva_por_sprint"].get(nome, {})}
        da_capacity = [e for e in ESPECIALIDADES if horas.get((nome, e))]
        for e in da_capacity:  # a página divide o total pelos dias de semana e tira os feriados: o total vai com eles
            total[e] = sum(horas[nome, e].values()) * len(semana(ini, fim))
        linhas.append(linha_sprint(nome, ini, fim, total, da_capacity))
    return linhas


def ausencias(sprints, horas, folgas):
    """Horas ausentes por especialidade, sem identificar pessoas. Folga lançada em um time vale para todos os da pessoa."""
    feriados = {date.fromisoformat(d) for d in CFG["feriados"]}
    por_dia, sem = {}, set()
    for nome, ini, fim in sprints:
        for d in semana(ini, fim):
            for p in () if d in feriados else (p for p in folgas if d in folgas[p]):
                descontos = {e: horas[nome, e][p] for e in ESPECIALIDADES if p in horas.get((nome, e), {})}
                esp = CFG["pessoas_reserva"].get(p)
                if not descontos and esp and not horas.get((nome, esp)):
                    descontos = {esp: CFG["desconto_reserva"][esp]}
                if not descontos:
                    sem.add(p)
                for e, h in descontos.items():
                    por_dia[e, d] = por_dia.get((e, d), 0) + h
    linhas = []
    for esp in ESPECIALIDADES:
        for d in sorted(x for e, x in por_dia if e == esp):
            h, ult = por_dia[esp, d], linhas[-1] if linhas else None
            if ult and ult["Activity"] == esp and ult["Horas"] == h and all(
                    x in feriados for x in semana(date.fromisoformat(ult["Fim"]), d)[1:-1]):
                ult["Fim"] = d.isoformat()
            else:
                linhas.append({"Activity": esp, "Início": d.isoformat(), "Fim": d.isoformat(), "Horas": h})
    return linhas, sorted(sem)


def manter_capacidade(sprints, antes):
    """Sem leitura da Capacity: repete a capacidade publicada nas sprints que não mudaram de data."""
    velhas = {(s["Sprint"], s["Data início"], s["Data fim"]): s for s in antes["calendario"]} if antes else {}
    return [velhas.get((s["Sprint"], s["Data início"], s["Data fim"]), s) for s in calendario(sprints, {})]


def data_pt(s):
    return datetime.strptime(s, "%d/%m/%Y").date()


def resumo_leitura(d):
    """Uma linha por demanda aberta e por sprint, com os campos separados por | na ordem de HISTORICO_*."""
    def linha(x, campos):
        return "|".join(str(x[c]).replace("|", "/") for c in campos)
    lida = datetime.fromisoformat(d["atualizado_em"]).date()
    return {
        "atualizado_em": d["atualizado_em"],
        "demandas": [linha(x, HISTORICO_DEMANDA) for x in d["demandas"]
                     if x["State"] not in ENCERRADAS and norm(x["Decisão Produto"]) != "rejeitada"],
        "calendario": [linha(s, HISTORICO_SPRINT) for s in d["calendario"] if data_pt(s["Data fim"]) >= lida],
        "ausencias": d["ausencias"],
        "feriados": d["feriados"],
    }


def historico(antes, agora):
    """Leituras de dias anteriores, da mais antiga para a mais nova. A última de cada dia substitui as outras do mesmo dia."""
    if not antes:
        return []
    dia_de = lambda h: datetime.fromisoformat(h["atualizado_em"]).astimezone(BRT).date()
    por_dia = {dia_de(h): h for h in antes.get("historico", [])}
    por_dia[dia_de(antes)] = resumo_leitura(antes)
    return [por_dia[d] for d in sorted(por_dia) if d < agora.date()][-HISTORICO_LEITURAS:]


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
        if any(not 0 <= float(s[c]) < 5000 for c in CAB_CAPACIDADE.values()):
            raise Erro(f"calendário: capacidade inesperada em {s['Sprint']}")
        fim_anterior = fim
    if not cal or fim_anterior < quando.date():
        raise Erro("o calendário não cobre a data de hoje")
    for a in novo["ausencias"]:
        if set(a) != {"Activity", "Início", "Fim", "Horas"} or a["Activity"] not in ESPECIALIDADES or not a["Horas"] > 0:
            raise Erro("ausência em formato inesperado")
    leituras = [datetime.fromisoformat(h["atualizado_em"]) for h in novo.get("historico", [])]
    if leituras != sorted(leituras) or any(q >= quando for q in leituras):
        raise Erro("histórico fora de ordem")
    if len(leituras) > HISTORICO_LEITURAS or any(
            x.count("|") != len(c) - 1 for h in novo.get("historico", [])
            for c, xs in ((HISTORICO_DEMANDA, h["demandas"]), (HISTORICO_SPRINT, h["calendario"])) for x in xs):
        raise Erro("histórico em formato inesperado")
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

    sprints = sprints_calendario(ler_json(os.path.join(base, ent["iteracoes"]), "["))
    pendencias, sem_atividade, sem_desconto = [], {}, []
    if "capacidades" in ent:
        brutos = [(c.get("time"), dia(c["inicio"]), dia(c["fim"]), ler_json(os.path.join(base, c["arquivo"]), "{")) for c in ent["capacidades"]]
        horas, dias_off, sem_atividade = ler_capacities(brutos, sprints, agora.date())
        cal = calendario(sprints, horas)
        folgas, sem_desconto = ausencias(sprints, horas, dias_off)
    else:
        cal, folgas = manter_capacidade(sprints, antes), antes["ausencias"] if antes else []
        pendencias.append("capacidade e ausências")
    novo = {
        "atualizado_em": agora.isoformat(timespec="seconds"),
        "demandas": demandas(itens, ent.get("ocultar", [])),
        "calendario": cal,
        "ausencias": folgas,
        "feriados": CFG["feriados"],
        "nao_atualizados": pendencias,
        "historico": historico(antes, agora),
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
        "ultima_sprint": cal[-1]["Sprint"],
        "capacidade": {s["Sprint"]: {"origem": s["Observações"], **{e: s[c] for e, c in CAB_CAPACIDADE.items()}} for s in cal if data_pt(s["Data fim"]) >= agora.date()},
        "sem_atividade_valida": sem_atividade, "ausencias": folgas, "folgas_sem_desconto": sem_desconto, "nao_atualizados": pendencias}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    try:
        main()
    except Erro as e:
        sys.exit(f"ERRO: {e}")
