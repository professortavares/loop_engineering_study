"""Agente de atendimento versionado com MLflow (models from code), usando a API do Claude.

O código fica neste arquivo, versionado no git. A instrução (o prompt já formatado)
e o modelo chegam pelo `model_config` no momento do registro, então cada versão do
agente guarda exatamente o prompt que foi usado.
"""

import os

from anthropic import Anthropic
from mlflow.models import set_model
from mlflow.pyfunc import ChatModel
from mlflow.types.llm import ChatChoice, ChatCompletionResponse, ChatMessage, ChatParams


class AgenteAtendimento(ChatModel):
    def load_context(self, context):
        config = context.model_config or {}
        self.instrucao = config["instrucao"]
        self.modelo = config.get("modelo", "claude-sonnet-5-5")
        self.max_tokens = config.get("max_tokens", 1024)
        self.cliente = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    def predict(self, context, messages: list[ChatMessage], params: ChatParams) -> ChatCompletionResponse:
        # A API do Claude recebe a instrução no parâmetro `system`, separado das mensagens.
        # Mensagens com papel "system" vindas do MLflow são somadas à instrução.
        instrucao = self.instrucao
        historico = []
        for m in messages:
            if m.role == "system":
                instrucao += "\n\n" + m.content
            else:
                historico.append({"role": m.role, "content": m.content})

        resposta = self.cliente.messages.create(
            model=self.modelo,
            max_tokens=self.max_tokens,
            system=instrucao,
            messages=historico,
        )
        texto = "".join(bloco.text for bloco in resposta.content if bloco.type == "text")

        return ChatCompletionResponse(
            choices=[ChatChoice(message=ChatMessage(role="assistant", content=texto))]
        )


set_model(AgenteAtendimento())
