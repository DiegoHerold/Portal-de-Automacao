# Biason Agent (.NET 10)

O Execution Plane do Portal de Automações, refeito em C#. Plano: `docs/agent/plano.md`.

Por enquanto só tem a biblioteca de confiança (Fase 2):

| Projeto | O quê |
|---|---|
| `src/Biason.Agent.Confianca` | Verificação das publicações assinadas (`contracts/release/v1`): JSON estrito e JCS (RFC 8785), key_id, ES256 em P1363, SemVer, declaração de chaves, envelope e pacote, na ordem fixa do contrato e com os mesmos códigos de recusa. Também o código de conferência e a mensagem assinada do cadastro (`contracts/enrollment/v1`). Sem dependência de terceiros. |
| `tests/Biason.Agent.Confianca.Tests` | xUnit contra os vetores e exemplos de `contracts/` (lidos do repositório, sem cópia): os mesmos que a biblioteca Python do Portal passa. |

A versão do produto e as regras de compilação (net10.0, nullable, avisos como erro) ficam só em
`Directory.Build.props`.

## Rodar os testes

Da raiz do repositório:

```
dotnet build agent -warnaserror
dotnet test agent
```

## Uso

```csharp
var verificador = new VerificadorDePublicacao(raizPem, TimeProvider.System);   // raizPem null: raiz não criada
ManifestoVerificado manifesto = verificador.VerificarPublicacao(
    envelope, pacote, declaracao, sequenciaVista, piso);                     // ou PublicacaoRecusada com o código
```

Quem verifica guarda a maior sequência de declaração já vista e o piso de cada chave (a maior
`versao_minima` aceita).
