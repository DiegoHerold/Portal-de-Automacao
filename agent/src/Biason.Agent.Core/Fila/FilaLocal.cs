using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Microsoft.Data.Sqlite;

namespace Biason.Agent.Core.Fila;

/// <summary>Uma mensagem esperando o <c>portal.ack</c>.</summary>
public sealed record MensagemNaFila(string MessageId, string Tipo, JsonNode Payload, int Envios, DateTimeOffset? UltimoEnvio);

/// <summary>O ack já mandado para um comando (o Portal reenvia o comando até receber; o Agent repete o mesmo ack).</summary>
public sealed record AckGuardado(string MessageId, JsonObject Payload);

/// <summary>
/// A fila local do núcleo (plano, seção 15), num SQLite em <c>estado\fila.db</c>:
/// <list type="bullet">
/// <item><b>saída</b>: o que o Agent manda e precisa chegar; fica até o <c>portal.ack</c> com o mesmo <c>message_id</c>, e é
/// reenviado igual (mesmo id) depois de cada reconexão;</item>
/// <item><b>quarentena</b>: o que o Portal recusou de vez (<c>portal.error</c> não repetível), para o diagnóstico;</item>
/// <item><b>comandos</b>: o ack de cada comando recebido, para um comando repetido receber o mesmo ack sem rodar de
/// novo, mesmo depois de o núcleo reiniciar.</item>
/// </list>
/// </summary>
public sealed class FilaLocal : IDisposable
{
    public const string Arquivo = "fila.db";

    /// <summary>Teto da saída: acima disso, o mais antigo vai para a quarentena (o Portal ficou fora tempo demais).</summary>
    public const int MaximoNaSaida = 5_000;

    public static readonly TimeSpan GuardarComandos = TimeSpan.FromDays(7);
    public static readonly TimeSpan GuardarQuarentena = TimeSpan.FromDays(30);

    private readonly SqliteConnection _conexao;
    private readonly TimeProvider _relogio;
    private readonly Lock _trava = new();

    public FilaLocal(string pastaDoEstado, TimeProvider relogio)
    {
        _relogio = relogio;
        Directory.CreateDirectory(pastaDoEstado);
        var texto = new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(pastaDoEstado, Arquivo),
            Mode = SqliteOpenMode.ReadWriteCreate,
            Pooling = false,
        };
        _conexao = new SqliteConnection(texto.ToString());
        _conexao.Open();
        Executar("PRAGMA journal_mode = WAL;");
        Executar("PRAGMA synchronous = FULL;");
        Executar("""
            CREATE TABLE IF NOT EXISTS saida (
                message_id   TEXT PRIMARY KEY,
                message_type TEXT NOT NULL,
                payload      TEXT NOT NULL,
                criada_em    TEXT NOT NULL,
                envios       INTEGER NOT NULL DEFAULT 0,
                ultimo_envio TEXT
            );
            CREATE TABLE IF NOT EXISTS quarentena (
                message_id   TEXT PRIMARY KEY,
                message_type TEXT NOT NULL,
                payload      TEXT NOT NULL,
                motivo       TEXT NOT NULL,
                em           TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS comandos (
                command_id     TEXT PRIMARY KEY,
                ack_message_id TEXT NOT NULL,
                ack_payload    TEXT NOT NULL,
                recebido_em    TEXT NOT NULL
            );
            """);
        Limpar();
    }

    /// <summary>Guarda para mandar. Devolve o <c>message_id</c>, que não muda nos reenvios.</summary>
    public string Enfileirar(string tipo, JsonNode payload)
    {
        string messageId = Protocolo.Protocolo.NovoMessageId();
        lock (_trava)
        {
            Executar(
                "INSERT INTO saida (message_id, message_type, payload, criada_em) VALUES ($id, $tipo, $payload, $agora)",
                ("$id", messageId),
                ("$tipo", tipo),
                ("$payload", payload.ToJsonString()),
                ("$agora", Agora()));
            int excesso = ContarSaida() - MaximoNaSaida;
            if (excesso > 0)
            {
                foreach (MensagemNaFila velha in LerPendentes().Take(excesso))
                {
                    MoverParaQuarentena(velha.MessageId, "fila_cheia");
                }
            }
        }

        return messageId;
    }

    /// <summary>Na ordem em que entraram.</summary>
    public IReadOnlyList<MensagemNaFila> Pendentes()
    {
        lock (_trava)
        {
            return LerPendentes();
        }
    }

    internal bool TemPendenciaDaJanela(string tentativa)
    {
        lock (_trava)
        {
            using var consulta = _conexao.CreateCommand();
            consulta.CommandText = """
                SELECT EXISTS(SELECT 1 FROM saida
                WHERE json_extract(payload, '$.execution_attempt_id') = $id
                    AND message_type IN ('execution.started', 'execution.event.batch', 'execution.completed',
                        'execution.cancelled', 'execution.failed'))
                """;
            consulta.Parameters.AddWithValue("$id", tentativa);
            return (long)consulta.ExecuteScalar()! != 0;
        }
    }

    internal JsonObject LerLogsDaJanela(string tentativa, long? antes)
    {
        const int limite = 10;
        lock (_trava)
        {
            using var consulta = _conexao.CreateCommand();
            consulta.CommandText = """
                SELECT s.rowid, json_extract(e.value, '$.payload.occurred_at'),
                    json_extract(e.value, '$.payload.payload.nivel'),
                    substr(json_extract(e.value, '$.payload.payload.texto'), 1, 500)
                FROM saida s, json_each(s.payload, '$.events') e
                WHERE s.message_type = 'execution.event.batch'
                    AND json_extract(s.payload, '$.execution_attempt_id') = $id
                    AND json_extract(e.value, '$.payload.type') = 'log'
                    AND ($antes IS NULL OR s.rowid < $antes)
                ORDER BY s.rowid DESC LIMIT $limite
                """;
            consulta.Parameters.AddWithValue("$id", tentativa);
            consulta.Parameters.AddWithValue("$antes", antes is { } cursor ? cursor : DBNull.Value);
            consulta.Parameters.AddWithValue("$limite", limite + 1);
            using SqliteDataReader leitor = consulta.ExecuteReader();
            var linhas = new JsonArray();
            long ultimo = 0;
            while (linhas.Count < limite && leitor.Read())
            {
                ultimo = leitor.GetInt64(0);
                linhas.Add(new JsonObject
                {
                    ["em"] = leitor.IsDBNull(1) ? null : leitor.GetString(1),
                    ["nivel"] = leitor.IsDBNull(2) ? null : leitor.GetString(2),
                    ["texto"] = leitor.IsDBNull(3) ? "" : leitor.GetString(3),
                });
            }
            return new JsonObject { ["linhas"] = linhas, ["antes"] = leitor.Read() ? JsonValue.Create(ultimo) : null };
        }
    }

    // Quem chama já está com a trava.
    private List<MensagemNaFila> LerPendentes()
    {
        {
            using SqliteCommand comando = _conexao.CreateCommand();
            comando.CommandText = "SELECT message_id, message_type, payload, envios, ultimo_envio FROM saida ORDER BY criada_em, rowid";
            using SqliteDataReader leitor = comando.ExecuteReader();
            var lista = new List<MensagemNaFila>();
            while (leitor.Read())
            {
                lista.Add(new MensagemNaFila(
                    leitor.GetString(0),
                    leitor.GetString(1),
                    JsonNode.Parse(leitor.GetString(2)) ?? new JsonObject(),
                    leitor.GetInt32(3),
                    leitor.IsDBNull(4) ? null : Tempo.Ler(leitor.GetString(4))));
            }

            return lista;
        }
    }

    public void MarcarEnvio(string messageId)
    {
        lock (_trava)
        {
            Executar(
                "UPDATE saida SET envios = envios + 1, ultimo_envio = $agora WHERE message_id = $id",
                ("$agora", Agora()),
                ("$id", messageId));
        }
    }

    /// <summary>O Portal confirmou: sai da fila. Devolve se a mensagem estava lá.</summary>
    public bool Confirmar(string messageId)
    {
        lock (_trava)
        {
            return Executar("DELETE FROM saida WHERE message_id = $id", ("$id", messageId)) > 0;
        }
    }

    /// <summary>O Portal recusou de vez: sai da saída e fica na quarentena, com o motivo.</summary>
    public bool PorEmQuarentena(string messageId, string motivo)
    {
        lock (_trava)
        {
            return MoverParaQuarentena(messageId, motivo);
        }
    }

    // Quem chama já está com a trava.
    private bool MoverParaQuarentena(string messageId, string motivo)
    {
        {
            int movidas = Executar(
                """
                INSERT OR REPLACE INTO quarentena (message_id, message_type, payload, motivo, em)
                SELECT message_id, message_type, payload, $motivo, $agora FROM saida WHERE message_id = $id
                """,
                ("$motivo", motivo),
                ("$agora", Agora()),
                ("$id", messageId));
            Executar("DELETE FROM saida WHERE message_id = $id", ("$id", messageId));
            return movidas > 0;
        }
    }

    /// <summary>O tipo de uma mensagem que ainda está na saída ou já foi para a quarentena (para o registro dizer o que o Portal recusou).</summary>
    public string? TipoDa(string messageId)
    {
        lock (_trava)
        {
            using SqliteCommand comando = _conexao.CreateCommand();
            comando.CommandText = """
                SELECT message_type FROM saida WHERE message_id = $id
                UNION ALL
                SELECT message_type FROM quarentena WHERE message_id = $id
                LIMIT 1
                """;
            comando.Parameters.AddWithValue("$id", messageId);
            return comando.ExecuteScalar() as string;
        }
    }

    public int ContarQuarentena()
    {
        lock (_trava)
        {
            using SqliteCommand comando = _conexao.CreateCommand();
            comando.CommandText = "SELECT COUNT(*) FROM quarentena";
            return Convert.ToInt32(comando.ExecuteScalar(), System.Globalization.CultureInfo.InvariantCulture);
        }
    }

    public AckGuardado? AckDoComando(string commandId)
    {
        lock (_trava)
        {
            using SqliteCommand comando = _conexao.CreateCommand();
            comando.CommandText = "SELECT ack_message_id, ack_payload FROM comandos WHERE command_id = $id";
            comando.Parameters.AddWithValue("$id", commandId);
            using SqliteDataReader leitor = comando.ExecuteReader();
            if (!leitor.Read())
            {
                return null;
            }

            JsonObject payload = JsonNode.Parse(leitor.GetString(1)) as JsonObject ?? new JsonObject();
            return new AckGuardado(leitor.GetString(0), payload);
        }
    }

    public void GuardarAckDoComando(string commandId, AckGuardado ack)
    {
        lock (_trava)
        {
            Executar(
                "INSERT OR IGNORE INTO comandos (command_id, ack_message_id, ack_payload, recebido_em) VALUES ($id, $msg, $payload, $agora)",
                ("$id", commandId),
                ("$msg", ack.MessageId),
                ("$payload", ack.Payload.ToJsonString()),
                ("$agora", Agora()));
        }
    }

    private int ContarSaida()
    {
        using SqliteCommand comando = _conexao.CreateCommand();
        comando.CommandText = "SELECT COUNT(*) FROM saida";
        return Convert.ToInt32(comando.ExecuteScalar(), System.Globalization.CultureInfo.InvariantCulture);
    }

    private void Limpar()
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        lock (_trava)
        {
            Executar("DELETE FROM comandos WHERE recebido_em < $limite", ("$limite", Tempo.Formatar(agora - GuardarComandos)));
            Executar("DELETE FROM quarentena WHERE em < $limite", ("$limite", Tempo.Formatar(agora - GuardarQuarentena)));
        }
    }

    private string Agora() => Tempo.Formatar(_relogio.GetUtcNow());

    private int Executar(string sql, params (string Nome, object Valor)[] parametros)
    {
        using SqliteCommand comando = _conexao.CreateCommand();
        comando.CommandText = sql;
        foreach ((string nome, object valor) in parametros)
        {
            comando.Parameters.AddWithValue(nome, valor);
        }

        return comando.ExecuteNonQuery();
    }

    public void Dispose()
    {
        _conexao.Dispose();
    }
}
