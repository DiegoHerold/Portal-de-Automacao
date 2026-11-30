using Microsoft.Win32;

namespace Biason.Agent.Service;

/// <summary>Qual núcleo subir e com que argumentos.</summary>
public sealed record ConfiguracaoDoVigia
{
    public const string NomeDoServico = "PortalBiason";
    public const string ChaveNoRegistro = @"SOFTWARE\Portal Biason";
    public const string ArquivoDoPonteiro = "versao-atual.txt";

    /// <summary>O executável do núcleo da versão apontada.</summary>
    public required string Nucleo { get; init; }

    /// <summary>O que o núcleo recebe (endereço do Portal, CA, pastas).</summary>
    public required IReadOnlyList<string> ArgumentosDoNucleo { get; init; }

    /// <summary>Onde o núcleo marca que está vivo (<c>estado\vivo</c>) e onde ficam os logs do vigia.</summary>
    public required string PastaDeDados { get; init; }

    public bool LogDoWindows { get; init; }

    public bool LogNoConsole { get; init; }

    /// <summary>Sem marca de vida por este tempo, o núcleo é tido como travado e reiniciado.</summary>
    public TimeSpan TravadoDepoisDe { get; init; } = TimeSpan.FromSeconds(90);

    public string PastaDosLogs => Path.Combine(PastaDeDados, "logs");

    public string ArquivoDoVivo => Path.Combine(PastaDeDados, "estado", "vivo");

    /// <summary>
    /// Como serviço: o que o instalador deixou. O vigia fica em <c>Program Files\Portal Biason</c>, o ponteiro
    /// (<c>versao-atual.txt</c>) diz qual <c>versions\&lt;v&gt;\</c> subir, a CA fica em <c>confianca\portal-ca.pem</c>, o
    /// endereço do Portal no registro (<c>HKLM\SOFTWARE\Portal Biason\PortalUrl</c>) e os dados em
    /// <c>ProgramData\Portal Biason</c>.
    /// </summary>
    public static ConfiguracaoDoVigia DoInstalador()
    {
        string instalacao = AppContext.BaseDirectory;
        string versao = File.ReadAllText(Path.Combine(instalacao, ArquivoDoPonteiro)).Trim();
        if (versao.Length == 0 || versao.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || versao.Contains("..", StringComparison.Ordinal))
        {
            throw new InvalidOperationException($"ponteiro de versão inválido: {versao}");
        }

        string nucleo = Path.Combine(instalacao, "versions", versao, "PortalBiason.Nucleo.exe");
        using RegistryKey? chave = Registry.LocalMachine.OpenSubKey(ChaveNoRegistro);
        string portal = chave?.GetValue("PortalUrl") as string
            ?? throw new InvalidOperationException($"falta PortalUrl em HKLM\\{ChaveNoRegistro}");
        string dados = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Portal Biason");
        string ca = Path.Combine(instalacao, "confianca", "portal-ca.pem");
        var argumentos = new List<string> { "--portal", portal, "--ca", ca, "--dados", dados, "--log-do-windows", "--parar-quando-entrada-fechar" };
        if (chave?.GetValue("Identidade") as string == "software")
        {
            // Instalado com IDENTIDADE=software: a chave fica fora do TPM (identidade fraca).
            argumentos.AddRange(["--identidade", "software"]);
        }

        return new ConfiguracaoDoVigia
        {
            Nucleo = nucleo,
            PastaDeDados = dados,
            LogDoWindows = true,
            ArgumentosDoNucleo = argumentos,
        };
    }

    /// <summary>
    /// Em primeiro plano (testes e diagnóstico): <c>--console --nucleo caminho.exe --dados pasta</c> e o resto vai igual
    /// para o núcleo.
    /// </summary>
    public static ConfiguracaoDoVigia DaLinhaDeComando(IReadOnlyList<string> argumentos)
    {
        string? nucleo = null;
        string? dados = null;
        double? travado = null;
        var doNucleo = new List<string>();
        for (int i = 0; i < argumentos.Count; i++)
        {
            string atual = argumentos[i];
            string? proximo = i + 1 < argumentos.Count ? argumentos[i + 1] : null;
            switch (atual)
            {
                case "--console":
                    continue;
                case "--nucleo":
                    nucleo = proximo;
                    i++;
                    continue;
                case "--travado-depois-de":
                    travado = double.Parse(proximo ?? "90", System.Globalization.CultureInfo.InvariantCulture);
                    i++;
                    continue;
                case "--dados":
                    dados = proximo;
                    break;
            }

            doNucleo.Add(atual);
        }

        if (nucleo is null || dados is null)
        {
            throw new ArgumentException("em primeiro plano: --nucleo e --dados são obrigatórios");
        }

        if (!doNucleo.Contains("--parar-quando-entrada-fechar"))
        {
            doNucleo.Add("--parar-quando-entrada-fechar");
        }

        return new ConfiguracaoDoVigia
        {
            Nucleo = nucleo,
            PastaDeDados = dados,
            LogNoConsole = true,
            ArgumentosDoNucleo = doNucleo,
            TravadoDepoisDe = TimeSpan.FromSeconds(travado ?? 90),
        };
    }
}
