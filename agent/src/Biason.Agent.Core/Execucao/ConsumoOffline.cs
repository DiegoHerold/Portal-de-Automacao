using Microsoft.Data.Sqlite;

namespace Biason.Agent.Core.Execucao;

internal enum ResultadoDoConsumoOffline { Consumida, JaConsumida, Revogada, Conflito }

/// <summary>Registra a decisão após a admissão e antes de solicitar o lançamento ao host.</summary>
internal sealed class ConsumoOffline : IDisposable
{
    private readonly SqliteConnection _conexao;
    private readonly Lock _trava = new();

    public ConsumoOffline(string pastaDoEstado)
    {
        _conexao = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = Path.Combine(pastaDoEstado, "execucao-offline.db"),
            Pooling = false,
        }.ToString());
        _conexao.Open();
        using var criar = _conexao.CreateCommand();
        criar.CommandText = """
            PRAGMA synchronous = FULL;
            CREATE TABLE IF NOT EXISTS consumos (
                autorizacao TEXT PRIMARY KEY NOT NULL,
                tentativa TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS revogacoes (
                autorizacao TEXT PRIMARY KEY NOT NULL
            );
            """;
        criar.ExecuteNonQuery();
    }

    public ResultadoDoConsumoOffline Consumir(Guid autorizacao, string tentativa)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(tentativa);
        lock (_trava)
        {
            using var transacao = _conexao.BeginTransaction(deferred: false);
            using var comando = _conexao.CreateCommand();
            comando.Transaction = transacao;
            comando.Parameters.AddWithValue("$autorizacao", autorizacao.ToString("D"));
            comando.Parameters.AddWithValue("$tentativa", tentativa);
            comando.CommandText = "SELECT tentativa FROM consumos WHERE autorizacao = $autorizacao";
            if (comando.ExecuteScalar() is string anterior)
            {
                return anterior == tentativa ? ResultadoDoConsumoOffline.JaConsumida : ResultadoDoConsumoOffline.Conflito;
            }
            comando.CommandText = "SELECT 1 FROM revogacoes WHERE autorizacao = $autorizacao";
            if (comando.ExecuteScalar() is not null) return ResultadoDoConsumoOffline.Revogada;

            comando.CommandText = "INSERT INTO consumos VALUES ($autorizacao, $tentativa) ON CONFLICT(tentativa) DO NOTHING";
            if (comando.ExecuteNonQuery() == 0) return ResultadoDoConsumoOffline.Conflito;
            transacao.Commit();
            return ResultadoDoConsumoOffline.Consumida;
        }
    }

    public bool Revogar(Guid autorizacao)
    {
        lock (_trava)
        {
            using var transacao = _conexao.BeginTransaction(deferred: false);
            using var comando = _conexao.CreateCommand();
            comando.Transaction = transacao;
            comando.Parameters.AddWithValue("$autorizacao", autorizacao.ToString("D"));
            comando.CommandText = "INSERT INTO revogacoes VALUES ($autorizacao) ON CONFLICT DO NOTHING";
            comando.ExecuteNonQuery();
            comando.CommandText = "SELECT 1 FROM consumos WHERE autorizacao = $autorizacao";
            bool jaConsumida = comando.ExecuteScalar() is not null;
            transacao.Commit();
            return jaConsumida;
        }
    }

    public void Dispose() => _conexao.Dispose();
}
