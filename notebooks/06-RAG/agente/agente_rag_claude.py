"""Agente RAG versionado com MLflow (models from code), usando Qdrant e a API do Claude.

O grafo tem três nós:
- recuperar: busca os trechos mais parecidos com a pergunta no Qdrant;
- gerar: responde com o Claude usando só esses trechos, citando a origem (usa o prompt `rag-responder`);
- sem_resposta: mensagem fixa quando nenhum trecho passa do limiar de similaridade.

O Qdrant precisa estar no ar (`QDRANT_URL`) e a coleção precisa ter sido indexada pelo notebook.
Os embeddings vêm da OpenAI, porque a Anthropic não oferece modelo de embeddings.
O `autolog` do LangChain grava um trace a cada invocação.
"""

import os

import mlflow
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage
from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from langgraph.graph import END, START, MessagesState, StateGraph
from mlflow.models import set_model

PROMPT_RESPONDER = "prompts:/rag-responder/1"
COLECAO = "politicas-loja"
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
K = 4
LIMIAR_SCORE = 0.35  # similaridade mínima do cosseno para um trecho ser usado

mlflow.langchain.autolog()

llm = ChatAnthropic(
    model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
    api_key=os.getenv("ANTHROPIC_API_KEY"),
    max_tokens=1024,
)
embeddings = OpenAIEmbeddings(model="text-embedding-3-small", api_key=os.getenv("OPENAI_API_KEY"))
vetores = QdrantVectorStore.from_existing_collection(
    collection_name=COLECAO,
    embedding=embeddings,
    url=QDRANT_URL,
)

prompt_responder = mlflow.genai.load_prompt(PROMPT_RESPONDER)


class Estado(MessagesState):
    contexto: str
    fontes: list[str]


def pergunta_atual(estado: Estado) -> str:
    return estado["messages"][-1].content


def recuperar(estado: Estado) -> dict:
    resultados = vetores.similarity_search_with_score(pergunta_atual(estado), k=K)
    relevantes = [(doc, score) for doc, score in resultados if score >= LIMIAR_SCORE]
    if not relevantes:
        return {"contexto": "", "fontes": []}

    contexto = "\n\n".join(
        f"[{doc.metadata['arquivo']}, p. {doc.metadata['pagina']}] {doc.page_content}"
        for doc, _ in relevantes
    )
    fontes = sorted({f"{doc.metadata['arquivo']}, p. {doc.metadata['pagina']}" for doc, _ in relevantes})
    return {"contexto": contexto, "fontes": fontes}


def apos_recuperacao(estado: Estado) -> str:
    return "gerar" if estado["contexto"] else "sem_resposta"


def gerar(estado: Estado) -> dict:
    mensagens = prompt_responder.format(contexto=estado["contexto"], pergunta=pergunta_atual(estado))
    resposta = llm.invoke(mensagens)
    # `.text` junta só os blocos de texto; com modelos que devolvem raciocínio, `.content` é uma lista.
    return {"messages": [AIMessage(content=resposta.text)]}


def sem_resposta(estado: Estado) -> dict:
    texto = "Não encontrei nas políticas da loja uma resposta para essa pergunta. Vou encaminhar a um atendente."
    return {"messages": [AIMessage(content=texto)]}


construtor = StateGraph(Estado)
construtor.add_node("recuperar", recuperar)
construtor.add_node("gerar", gerar)
construtor.add_node("sem_resposta", sem_resposta)

construtor.add_edge(START, "recuperar")
construtor.add_conditional_edges("recuperar", apos_recuperacao, ["gerar", "sem_resposta"])
construtor.add_edge("gerar", END)
construtor.add_edge("sem_resposta", END)

grafo_agente = construtor.compile()

set_model(grafo_agente)
