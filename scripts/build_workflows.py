"""Builds the n8n workflow JSON files in workflows/.

Keeping the workflows as Python dicts makes the prompts and the schema easy to
review in one place. Run: python scripts/build_workflows.py
Then import them in n8n (Workflows > Import from file) or with `n8n import:workflow`.
"""
import json
import os
from pathlib import Path

OUT = Path(os.getenv("N8N_WORKFLOWS_OUT", Path(__file__).resolve().parent.parent / "workflows"))
GEMINI_MODEL = "models/gemini-3.5-flash-lite"
# The credential id only exists in your local n8n. Committed files never carry it:
# set N8N_GEMINI_CRED_ID only when building a copy to import locally.
GEMINI_CRED_ID = os.getenv("N8N_GEMINI_CRED_ID")

TIPOS = ["manutencao", "transferencia", "baixa", "extravio", "compra", "outro"]
URGENCIAS = ["baixa", "media", "alta"]

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": TIPOS},
        "urgencia": {"type": "string", "enum": URGENCIAS},
        "setor": {"type": "string", "description": "Setor normalizado, ex.: Financeiro, Recursos Humanos"},
        "plaqueta": {"type": ["string", "null"], "description": "Número da plaqueta com 6 dígitos, ou null"},
        "resumo": {"type": "string", "description": "Resumo do pedido em uma frase"},
    },
    "required": ["tipo", "urgencia", "setor", "plaqueta", "resumo"],
}

TRIAGE_PROMPT = """Você faz a triagem de chamados do setor de Patrimônio de uma empresa.
Classifique o chamado abaixo.

Regras:
- tipo: manutencao (conserto, defeito), transferencia (mudar o bem de setor/unidade),
  baixa (descartar, doar, vender um bem), extravio (bem sumido ou furtado),
  compra (pedido de bem novo), outro (qualquer outra coisa).
- urgencia: alta se parar o trabalho de alguém, envolver segurança, veículo parado ou furto;
  media se atrapalhar mas houver alternativa; baixa se puder esperar.
- setor: o setor de quem pediu, com nome padronizado (ex.: "rh" -> "Recursos Humanos", "ti" -> "Tecnologia da Informação").
- plaqueta: o número de patrimônio com 6 dígitos (complete com zeros à esquerda); null se não houver.
- resumo: uma frase curta em português.

Chamado:
Nome: {{ $json.nome }}
Setor informado: {{ $json.setor_informado }}
Plaqueta informada: {{ $json.plaqueta_informada || "não informada" }}
Descrição: {{ $json.descricao }}"""

REPORT_PROMPT = """Você é o assistente do setor de Patrimônio. Escreva o relatório do dia
em português, com no máximo 150 palavras, para o gestor ler em 1 minuto.
Comece pelos chamados de urgência alta. Cite plaquetas quando houver.
Não invente nada além dos dados.

Dados de hoje ({{ $json.data }}):
Total de chamados: {{ $json.total }}
Por tipo: {{ JSON.stringify($json.por_tipo) }}
Por urgência: {{ JSON.stringify($json.por_urgencia) }}
Chamados de urgência alta: {{ JSON.stringify($json.altas) }}"""


def node(name, type_, version, position, parameters, **extra):
    n = {"parameters": parameters, "name": name, "type": type_, "typeVersion": version, "position": position}
    n.update(extra)
    return n


def assign(name, value, type_="string"):
    return {"id": name, "name": name, "value": value, "type": type_}


def table(name):
    return {"__rl": True, "mode": "name", "value": name}


def gemini(name, position, temperature):
    extra = {}
    if GEMINI_CRED_ID:
        extra["credentials"] = {"googlePalmApi": {"id": GEMINI_CRED_ID, "name": "Google Gemini"}}
    return node(name, "@n8n/n8n-nodes-langchain.lmChatGoogleGemini", 1, position,
                {"modelName": GEMINI_MODEL, "options": {"temperature": temperature}}, **extra)


def setup_workflow():
    cols_chamados = ["nome", "setor_informado", "plaqueta_informada", "descricao", "origem",
                     "tipo", "urgencia", "setor", "plaqueta", "resumo"]
    return {
        "name": "00 - Setup: criar tabelas",
        "nodes": [
            node("Executar uma vez", "n8n-nodes-base.manualTrigger", 1, [0, 0], {}),
            node("Ou chamar por URL", "n8n-nodes-base.webhook", 2, [0, 200], {
                "httpMethod": "POST", "path": "setup-tabelas", "responseMode": "lastNode", "options": {},
            }, webhookId="b3c1f0de-5a51-4d2e-9a77-0c1a7f0a0004"),
            node("Criar tabela chamados", "n8n-nodes-base.dataTable", 1.1, [220, 0], {
                "resource": "table", "operation": "create", "tableName": "chamados",
                "columns": {"column": [{"name": c, "type": "string"} for c in cols_chamados]},
                "options": {"createIfNotExists": True},
            }),
            node("Criar tabela relatorios", "n8n-nodes-base.dataTable", 1.1, [440, 0], {
                "resource": "table", "operation": "create", "tableName": "relatorios",
                "columns": {"column": [{"name": "data", "type": "string"}, {"name": "total", "type": "number"},
                                       {"name": "relatorio", "type": "string"}]},
                "options": {"createIfNotExists": True},
            }, executeOnce=True),
        ],
        "connections": {
            "Executar uma vez": {"main": [[{"node": "Criar tabela chamados", "type": "main", "index": 0}]]},
            "Ou chamar por URL": {"main": [[{"node": "Criar tabela chamados", "type": "main", "index": 0}]]},
            "Criar tabela chamados": {"main": [[{"node": "Criar tabela relatorios", "type": "main", "index": 0}]]},
        },
        "settings": {"executionOrder": "v1"},
    }


def triage_workflow():
    form_fields = [
        {"fieldLabel": "Seu nome", "requiredField": True},
        {"fieldLabel": "Setor", "requiredField": True, "placeholder": "Ex.: Financeiro"},
        {"fieldLabel": "Plaqueta do bem", "placeholder": "Opcional. Ex.: 000123"},
        {"fieldLabel": "Descreva o pedido", "fieldType": "textarea", "requiredField": True},
    ]
    from_form = "$('Formulário de chamado').isExecuted"
    normalize = [
        assign("nome", f"={{{{ {from_form} ? $json['Seu nome'] : $json.body.nome }}}}"),
        assign("setor_informado", f"={{{{ {from_form} ? $json['Setor'] : $json.body.setor }}}}"),
        assign("plaqueta_informada", f"={{{{ ({from_form} ? $json['Plaqueta do bem'] : $json.body.plaqueta) || '' }}}}"),
        assign("descricao", f"={{{{ {from_form} ? $json['Descreva o pedido'] : $json.body.descricao }}}}"),
        assign("origem", f"={{{{ {from_form} ? 'formulario' : 'api' }}}}"),
    ]
    row = [assign(k, f"={{{{ $('Normalizar entrada').item.json.{k} }}}}") for k in
           ["nome", "setor_informado", "plaqueta_informada", "descricao", "origem"]]
    row += [assign(k, f"={{{{ $json.output.{k} ?? '' }}}}") for k in ["tipo", "urgencia", "setor", "plaqueta", "resumo"]]

    return {
        "name": "01 - Triagem de chamados de patrimônio (IA)",
        "nodes": [
            node("Formulário de chamado", "n8n-nodes-base.formTrigger", 2.2, [0, 0], {
                "formTitle": "Chamado de Patrimônio",
                "formDescription": "Peça conserto, transferência, baixa ou compra de um bem. A IA classifica o pedido na hora.",
                "formFields": {"values": form_fields},
                "options": {"appendAttribution": False, "buttonLabel": "Enviar chamado"},
            }, webhookId="b3c1f0de-5a51-4d2e-9a77-0c1a7f0a0001"),
            node("API (webhook)", "n8n-nodes-base.webhook", 2, [0, 220], {
                "httpMethod": "POST", "path": "triagem", "responseMode": "lastNode", "options": {},
            }, webhookId="b3c1f0de-5a51-4d2e-9a77-0c1a7f0a0002"),
            node("Normalizar entrada", "n8n-nodes-base.set", 3.4, [240, 100], {
                "assignments": {"assignments": normalize}, "options": {},
            }),
            node("Classificar com IA", "@n8n/n8n-nodes-langchain.chainLlm", 1.5, [480, 100], {
                "promptType": "define", "text": "=" + TRIAGE_PROMPT, "hasOutputParser": True,
            }, retryOnFail=True, maxTries=3, waitBetweenTries=5000),
            gemini("Gemini", [440, 320], 0),
            node("Formato da resposta", "@n8n/n8n-nodes-langchain.outputParserStructured", 1.2, [620, 320], {
                "schemaType": "manual", "inputSchema": json.dumps(TRIAGE_SCHEMA, ensure_ascii=False, indent=2),
            }),
            node("Montar registro", "n8n-nodes-base.set", 3.4, [840, 100], {
                "assignments": {"assignments": row}, "options": {},
            }),
            node("Salvar em chamados", "n8n-nodes-base.dataTable", 1.1, [1060, 100], {
                "resource": "row", "operation": "insert", "dataTableId": table("chamados"),
                "columns": {"mappingMode": "autoMapInputData", "value": {}, "matchingColumns": [], "schema": []},
                "options": {},
            }),
            node("Veio do formulário?", "n8n-nodes-base.if", 2.2, [1280, 100], {
                "conditions": {
                    "options": {"caseSensitive": True, "typeValidation": "strict", "version": 2},
                    "combinator": "and",
                    "conditions": [{
                        "id": "origem", "operator": {"type": "string", "operation": "equals"},
                        "leftValue": "={{ $('Montar registro').item.json.origem }}", "rightValue": "formulario",
                    }],
                },
                "options": {},
            }),
            node("Mostrar resultado", "n8n-nodes-base.form", 1, [1500, 0], {
                "operation": "completion",
                "completionTitle": "Chamado registrado",
                "completionMessage": "={{ 'Tipo: ' + $('Montar registro').item.json.tipo + ' | Urgência: ' + "
                                     "$('Montar registro').item.json.urgencia + ' | Setor: ' + $('Montar registro').item.json.setor + "
                                     "'\\n' + $('Montar registro').item.json.resumo }}",
                "options": {},
            }, webhookId="b3c1f0de-5a51-4d2e-9a77-0c1a7f0a0003"),
            node("Resposta da API", "n8n-nodes-base.set", 3.4, [1500, 220], {
                "assignments": {"assignments": [assign(k, f"={{{{ $('Montar registro').item.json.{k} }}}}") for k in
                                                ["nome", "setor_informado", "plaqueta_informada", "descricao", "origem",
                                                 "tipo", "urgencia", "setor", "plaqueta", "resumo"]]},
                "options": {},
            }),
        ],
        "connections": {
            "Formulário de chamado": {"main": [[{"node": "Normalizar entrada", "type": "main", "index": 0}]]},
            "API (webhook)": {"main": [[{"node": "Normalizar entrada", "type": "main", "index": 0}]]},
            "Normalizar entrada": {"main": [[{"node": "Classificar com IA", "type": "main", "index": 0}]]},
            "Gemini": {"ai_languageModel": [[{"node": "Classificar com IA", "type": "ai_languageModel", "index": 0}]]},
            "Formato da resposta": {"ai_outputParser": [[{"node": "Classificar com IA", "type": "ai_outputParser", "index": 0}]]},
            "Classificar com IA": {"main": [[{"node": "Montar registro", "type": "main", "index": 0}]]},
            "Montar registro": {"main": [[{"node": "Salvar em chamados", "type": "main", "index": 0}]]},
            "Salvar em chamados": {"main": [[{"node": "Veio do formulário?", "type": "main", "index": 0}]]},
            "Veio do formulário?": {"main": [
                [{"node": "Mostrar resultado", "type": "main", "index": 0}],
                [{"node": "Resposta da API", "type": "main", "index": 0}],
            ]},
        },
        "settings": {"executionOrder": "v1"},
    }


AGGREGATE_JS = """// Keeps only today's requests (America/Sao_Paulo) and counts them by type and urgency.
const hoje = new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' });
const doDia = $input.all().map(i => i.json).filter(r =>
  new Date(r.createdAt).toLocaleDateString('sv-SE', { timeZone: 'America/Sao_Paulo' }) === hoje);

const contar = (campo) => doDia.reduce((acc, r) => {
  acc[r[campo]] = (acc[r[campo]] || 0) + 1;
  return acc;
}, {});

return [{
  json: {
    data: hoje,
    total: doDia.length,
    por_tipo: contar('tipo'),
    por_urgencia: contar('urgencia'),
    altas: doDia.filter(r => r.urgencia === 'alta')
                .map(r => ({ plaqueta: r.plaqueta, setor: r.setor, resumo: r.resumo })),
  },
}];"""


def report_workflow():
    return {
        "name": "02 - Relatório diário de chamados (IA)",
        "nodes": [
            node("Todo dia às 18h", "n8n-nodes-base.scheduleTrigger", 1.2, [0, 0], {
                "rule": {"interval": [{"triggerAtHour": 18}]},
            }),
            node("Rodar agora", "n8n-nodes-base.manualTrigger", 1, [0, 200], {}),
            node("Ou chamar por URL", "n8n-nodes-base.webhook", 2, [0, 400], {
                "httpMethod": "POST", "path": "relatorio-diario", "responseMode": "lastNode", "options": {},
            }, webhookId="b3c1f0de-5a51-4d2e-9a77-0c1a7f0a0005"),
            node("Ler chamados", "n8n-nodes-base.dataTable", 1.1, [300, 200], {
                "resource": "row", "operation": "get", "dataTableId": table("chamados"),
                "returnAll": True, "options": {},
            }, alwaysOutputData=True),
            node("Resumir o dia", "n8n-nodes-base.code", 2, [540, 200], {"jsCode": AGGREGATE_JS}),
            node("Escrever relatório", "@n8n/n8n-nodes-langchain.chainLlm", 1.5, [780, 200], {
                "promptType": "define", "text": "=" + REPORT_PROMPT,
            }, retryOnFail=True, maxTries=3, waitBetweenTries=5000),
            gemini("Gemini", [780, 420], 0.3),
            node("Salvar relatório", "n8n-nodes-base.dataTable", 1.1, [1100, 200], {
                "resource": "row", "operation": "insert", "dataTableId": table("relatorios"),
                "columns": {
                    "mappingMode": "defineBelow",
                    "value": {
                        "data": "={{ $('Resumir o dia').item.json.data }}",
                        "total": "={{ $('Resumir o dia').item.json.total }}",
                        "relatorio": "={{ $json.text }}",
                    },
                    "matchingColumns": [],
                    "schema": [
                        {"id": "data", "displayName": "data", "type": "string", "display": True, "defaultMatch": False, "required": False},
                        {"id": "total", "displayName": "total", "type": "number", "display": True, "defaultMatch": False, "required": False},
                        {"id": "relatorio", "displayName": "relatorio", "type": "string", "display": True, "defaultMatch": False, "required": False},
                    ],
                },
                "options": {},
            }),
        ],
        "connections": {
            "Todo dia às 18h": {"main": [[{"node": "Ler chamados", "type": "main", "index": 0}]]},
            "Rodar agora": {"main": [[{"node": "Ler chamados", "type": "main", "index": 0}]]},
            "Ou chamar por URL": {"main": [[{"node": "Ler chamados", "type": "main", "index": 0}]]},
            "Ler chamados": {"main": [[{"node": "Resumir o dia", "type": "main", "index": 0}]]},
            "Resumir o dia": {"main": [[{"node": "Escrever relatório", "type": "main", "index": 0}]]},
            "Gemini": {"ai_languageModel": [[{"node": "Escrever relatório", "type": "ai_languageModel", "index": 0}]]},
            "Escrever relatório": {"main": [[{"node": "Salvar relatório", "type": "main", "index": 0}]]},
        },
        "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo"},
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for filename, wf in [
        ("00-setup-tabelas.json", setup_workflow()),
        ("01-triagem-chamados.json", triage_workflow()),
        ("02-relatorio-diario.json", report_workflow()),
    ]:
        (OUT / filename).write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")
        print("wrote", filename)


if __name__ == "__main__":
    main()
