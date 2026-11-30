namespace Biason.Agent.Confianca;

/// <summary>CRC-32 do ZIP (IEEE 802.3, polinômio refletido 0xEDB88320).</summary>
internal sealed class Crc32
{
    private static readonly uint[] Tabela = CriarTabela();

    private uint _estado = 0xFFFFFFFF;

    public uint Valor => ~_estado;

    public void Acrescentar(ReadOnlySpan<byte> dados)
    {
        foreach (byte valor in dados)
        {
            uint indice = (_estado ^ valor) & 0xFF;
            _estado = Tabela[indice] ^ (_estado >> 8);
        }
    }

    private static uint[] CriarTabela()
    {
        var tabela = new uint[256];
        for (uint n = 0; n < 256; n++)
        {
            uint valor = n;
            for (int bit = 0; bit < 8; bit++)
            {
                valor = (valor & 1) != 0 ? 0xEDB88320 ^ (valor >> 1) : valor >> 1;
            }

            tabela[n] = valor;
        }

        return tabela;
    }
}
