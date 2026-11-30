namespace Biason.Agent.Core;

/// <summary>
/// Espera entre tentativas que dobra até um teto, com sorteio no intervalo inteiro ("full jitter"). Assim muitas máquinas
/// que caíram juntas não voltam juntas (plano, seção 16: espera aleatória curta é o que não repetir).
/// </summary>
public sealed class EsperaCrescente
{
    private readonly TimeSpan _inicial;
    private readonly TimeSpan _teto;
    private readonly Random _sorteio;
    private int _tentativas;

    public EsperaCrescente(TimeSpan inicial, TimeSpan teto, Random? sorteio = null)
    {
        if (inicial <= TimeSpan.Zero || teto < inicial)
        {
            throw new ArgumentException("inicial > 0 e teto >= inicial");
        }

        _inicial = inicial;
        _teto = teto;
        _sorteio = sorteio ?? Random.Shared;
    }

    public int Tentativas => _tentativas;

    /// <summary>A próxima espera: entre a metade e o total do limite atual, que dobra a cada vez até o teto.</summary>
    public TimeSpan Proxima()
    {
        double limite = Math.Min(_teto.TotalMilliseconds, _inicial.TotalMilliseconds * Math.Pow(2, Math.Min(_tentativas, 30)));
        _tentativas++;
        double sorteado = (limite / 2) + (_sorteio.NextDouble() * limite / 2);
        return TimeSpan.FromMilliseconds(sorteado);
    }

    public void Zerar()
    {
        _tentativas = 0;
    }
}
