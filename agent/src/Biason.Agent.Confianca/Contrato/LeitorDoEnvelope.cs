using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Contrato;

/// <summary>Envelope na forma do contrato. <see cref="ConteudoDoManifesto"/> é o objeto <c>manifesto</c>, que as chaves assinam.</summary>
internal sealed record EnvelopeLido(ValorJson ConteudoDoManifesto, Manifesto Manifesto, IReadOnlyList<AssinaturaLida> Assinaturas);

/// <summary><c>manifesto-assinado.schema.json</c> e a regra que o schema não expressa: key_id das assinaturas únicos.</summary>
internal static class LeitorDoEnvelope
{
    private static readonly string[] CamposDoEnvelope = ["manifesto", "assinaturas"];

    public static EnvelopeLido Ler(ValorJson documento)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(documento, "", CamposDoEnvelope);
        ValorJson conteudo = campos["manifesto"];
        Manifesto manifesto = LeitorDoManifesto.Ler(conteudo, "/manifesto");
        IReadOnlyList<AssinaturaLida> assinaturas = LerAssinaturas(campos["assinaturas"], "/assinaturas");
        return new EnvelopeLido(conteudo, manifesto, assinaturas);
    }

    private static List<AssinaturaLida> LerAssinaturas(ValorJson valor, string onde)
    {
        IReadOnlyList<ValorJson> itens = Forma.Lista(valor, onde, minimo: 1, maximo: Limites.Assinaturas);
        var assinaturas = new List<AssinaturaLida>();
        for (int i = 0; i < itens.Count; i++)
        {
            assinaturas.Add(LeitorDaDeclaracao.LerAssinatura(itens[i], $"{onde}/{i}"));
        }

        Forma.Unicos(assinaturas.Select(assinatura => assinatura.KeyId), onde, "key_id da assinatura");
        return assinaturas;
    }
}

/// <summary>
/// <c>manifesto.schema.json</c> e as regras que o schema não expressa: caminhos únicos, nomes de wheel únicos e o
/// caminho da entrada é um dos arquivos do pacote.
/// </summary>
internal static class LeitorDoManifesto
{
    private static readonly string[] Obrigatorios = ["formato", "tipo", "chave", "versao", "versao_minima", "publicado_em"];
    private static readonly string[] Opcionais = ["commit", "pacote", "arquivos", "dependencias", "entrada"];
    private static readonly string[] ObrigatoriosDaEntrada = ["modo", "tipo"];
    private static readonly string[] CamposOpcionaisDaEntrada = ["caminho", "modulo", "funcao", "argumentos"];
    private static readonly string[] CamposDoPacote = ["sha256", "tamanho"];
    private static readonly string[] CamposDoArquivo = ["caminho", "sha256", "tamanho"];
    private static readonly string[] CamposDasDependencias = ["lock_sha256", "wheels"];
    private static readonly string[] CamposDaWheel = ["nome", "sha256"];

    public static Manifesto Ler(ValorJson valor, string onde)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(valor, onde, Obrigatorios, Opcionais);

        Forma.Constante(campos["formato"], $"{onde}/formato", Forma.FormatoDoManifesto);
        TipoDePublicacao tipo = Forma.Tipo(campos["tipo"], $"{onde}/tipo");
        string chave = Forma.ChaveDoManifesto(campos["chave"], $"{onde}/chave");
        string versao = Forma.Versao(campos["versao"], $"{onde}/versao");
        string versaoMinima = Forma.Versao(campos["versao_minima"], $"{onde}/versao_minima");
        DateTimeOffset publicadoEm = Forma.DataHora(campos["publicado_em"], $"{onde}/publicado_em");
        // Pasta (Fase 5c): sem pacote, sempre com os arquivos; os outros tipos, sempre com pacote.
        PacoteDeclarado? pacote = null;
        if (campos.TryGetValue("pacote", out ValorJson? valorDoPacote))
        {
            if (tipo == TipoDePublicacao.Pasta)
            {
                throw Forma.Invalido($"{onde}/pacote", "pasta não tem pacote");
            }

            pacote = LerPacote(valorDoPacote, $"{onde}/pacote");
        }
        else if (tipo != TipoDePublicacao.Pasta)
        {
            throw Forma.Invalido(onde, "falta pacote");
        }

        string? commit = null;
        if (campos.TryGetValue("commit", out ValorJson? valorDoCommit))
        {
            commit = Forma.Commit(valorDoCommit, $"{onde}/commit");
        }

        IReadOnlyList<ArquivoDoPacote>? arquivos = null;
        if (campos.TryGetValue("arquivos", out ValorJson? valorDosArquivos))
        {
            arquivos = LerArquivos(valorDosArquivos, $"{onde}/arquivos");
        }

        Dependencias? dependencias = null;
        if (campos.TryGetValue("dependencias", out ValorJson? valorDasDependencias))
        {
            if (tipo == TipoDePublicacao.Pasta)
            {
                throw Forma.Invalido($"{onde}/dependencias", "pasta não tem dependências no manifesto");
            }

            dependencias = LerDependencias(valorDasDependencias, $"{onde}/dependencias");
        }

        if (tipo == TipoDePublicacao.Pasta && arquivos is null)
        {
            throw Forma.Invalido(onde, "falta arquivos (pasta)");
        }

        // A entrada: obrigatória na automação e na pasta, proibida nos outros tipos.
        bool comEntrada = tipo is TipoDePublicacao.Automacao or TipoDePublicacao.Pasta;
        Entrada? entrada = null;
        if (campos.TryGetValue("entrada", out ValorJson? valorDaEntrada))
        {
            if (!comEntrada)
            {
                throw Forma.Invalido($"{onde}/entrada", "só automação e pasta têm entrada");
            }

            entrada = LerEntrada(valorDaEntrada, $"{onde}/entrada");
            if (entrada.Caminho is not null && (arquivos is null || !arquivos.Any(arquivo => arquivo.Caminho == entrada.Caminho)))
            {
                throw Forma.Invalido($"{onde}/entrada/caminho", "não é um dos arquivos do pacote");
            }
        }
        else if (comEntrada)
        {
            throw Forma.Invalido(onde, "falta entrada (automação ou pasta)");
        }

        return new Manifesto(tipo, chave, versao, versaoMinima, publicadoEm, commit, pacote, arquivos, dependencias, entrada);
    }

    /// <summary>Cada tipo leva só os campos dele: caminho (powershell-script, executable), modulo e funcao (Python).</summary>
    private static Entrada LerEntrada(ValorJson valor, string onde)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(valor, onde, ObrigatoriosDaEntrada, CamposOpcionaisDaEntrada);
        ModoDaEntrada modo = Forma.ModoDaEntrada(campos["modo"], $"{onde}/modo");
        TipoDaEntrada tipo = Forma.TipoDaEntrada(campos["tipo"], $"{onde}/tipo");

        string[] exigidos = tipo switch
        {
            TipoDaEntrada.PowershellScript or TipoDaEntrada.Executable => ["caminho"],
            TipoDaEntrada.PythonModule => ["modulo"],
            _ => ["modulo", "funcao"],
        };
        foreach (string campo in CamposOpcionaisDaEntrada.Where(campo => campo != "argumentos"))
        {
            bool exigido = exigidos.Contains(campo);
            if (exigido != campos.ContainsKey(campo))
            {
                throw Forma.Invalido(onde, exigido ? $"falta {campo}" : $"{campo} não vale neste tipo de entrada");
            }
        }

        string? caminho = campos.TryGetValue("caminho", out ValorJson? valorDoCaminho) ? Forma.Caminho(valorDoCaminho, $"{onde}/caminho") : null;
        string? modulo = campos.TryGetValue("modulo", out ValorJson? valorDoModulo) ? Forma.ModuloPython(valorDoModulo, $"{onde}/modulo") : null;
        string? funcao = campos.TryGetValue("funcao", out ValorJson? valorDaFuncao) ? Forma.FuncaoPython(valorDaFuncao, $"{onde}/funcao") : null;

        var argumentos = new List<string>();
        if (campos.TryGetValue("argumentos", out ValorJson? valorDosArgumentos))
        {
            IReadOnlyList<ValorJson> itens = Forma.Lista(valorDosArgumentos, $"{onde}/argumentos", minimo: 0, maximo: Limites.Argumentos);
            for (int i = 0; i < itens.Count; i++)
            {
                argumentos.Add(Forma.Argumento(itens[i], $"{onde}/argumentos/{i}"));
            }
        }

        return new Entrada(modo, tipo, caminho, modulo, funcao, argumentos);
    }

    private static PacoteDeclarado LerPacote(ValorJson valor, string onde)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(valor, onde, CamposDoPacote);
        string sha256 = Forma.Sha256(campos["sha256"], $"{onde}/sha256");
        long tamanho = Forma.Inteiro(campos["tamanho"], $"{onde}/tamanho", minimo: 1);
        return new PacoteDeclarado(sha256, tamanho);
    }

    private static List<ArquivoDoPacote> LerArquivos(ValorJson valor, string onde)
    {
        IReadOnlyList<ValorJson> itens = Forma.Lista(valor, onde, minimo: 1, maximo: Limites.Arquivos);
        var arquivos = new List<ArquivoDoPacote>();
        for (int i = 0; i < itens.Count; i++)
        {
            string ondeDoItem = $"{onde}/{i}";
            IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(itens[i], ondeDoItem, CamposDoArquivo);
            string caminho = Forma.Caminho(campos["caminho"], $"{ondeDoItem}/caminho");
            string sha256 = Forma.Sha256(campos["sha256"], $"{ondeDoItem}/sha256");
            long tamanho = Forma.Inteiro(campos["tamanho"], $"{ondeDoItem}/tamanho", minimo: 0);
            arquivos.Add(new ArquivoDoPacote(caminho, sha256, tamanho));
        }

        Forma.Unicos(arquivos.Select(arquivo => arquivo.Caminho), onde, "caminho");
        return arquivos;
    }

    private static Dependencias LerDependencias(ValorJson valor, string onde)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(valor, onde, CamposDasDependencias);
        string lockSha256 = Forma.Sha256(campos["lock_sha256"], $"{onde}/lock_sha256");
        IReadOnlyList<ValorJson> itens = Forma.Lista(campos["wheels"], $"{onde}/wheels", minimo: 0, maximo: Limites.Wheels);
        var wheels = new List<Wheel>();
        for (int i = 0; i < itens.Count; i++)
        {
            string ondeDoItem = $"{onde}/wheels/{i}";
            IReadOnlyDictionary<string, ValorJson> camposDaWheel = Forma.Objeto(itens[i], ondeDoItem, CamposDaWheel);
            string nome = Forma.NomeDaWheel(camposDaWheel["nome"], $"{ondeDoItem}/nome");
            string sha256 = Forma.Sha256(camposDaWheel["sha256"], $"{ondeDoItem}/sha256");
            wheels.Add(new Wheel(nome, sha256));
        }

        Forma.Unicos(wheels.Select(wheel => wheel.Nome), $"{onde}/wheels", "nome de wheel");
        return new Dependencias(lockSha256, wheels);
    }
}
