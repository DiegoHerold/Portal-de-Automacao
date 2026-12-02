using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Bandeja;

/// <summary>
/// "Assinar esta pasta" (Fase 5c, ADR-042): a chave de conteúdo deste PC assina o manifesto da pasta (tipo <c>pasta</c>
/// do <c>contracts/release/v1</c>). A chave fica cifrada com senha em <c>%USERPROFILE%\Portal Biason - chaves\</c>, no
/// mesmo formato da <c>tools/publicacao</c> (PKCS#8 PBES2: PBKDF2-HMAC-SHA256 600 000 iterações e AES-256-CBC), e a senha
/// só é digitada na caixa da janela: nunca passa pela página nem pelo Portal. Antes de assinar, a janela confere que o
/// manifesto é desta pasta agora (cada arquivo) e da entrada do <c>automation.yaml</c>: um Portal invadido não consegue
/// fazer a janela assinar outra coisa.
/// </summary>
public static class AssinaturaDaPasta
{
    public const int IteracoesDaSenha = 600_000;
    public const int TamanhoMinimoDaSenha = 16;

    public static string PastaDasChaves { get; set; } =
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Portal Biason - chaves");

    public static string ArquivoDaPrivada => Path.Combine(PastaDasChaves, "chave-conteudo-privada.pem");

    public static string ArquivoDaPublica => Path.Combine(PastaDasChaves, "chave-conteudo.pem");

    public static bool ExisteChave => File.Exists(ArquivoDaPrivada);

    /// <summary>Senha forte: 16 caracteres ou mais, com pelo menos três tipos (minúscula, maiúscula, número, símbolo), ou 24 ou mais.</summary>
    public static string? ProblemaDaSenha(string senha)
    {
        if (senha.Length < TamanhoMinimoDaSenha)
        {
            return $"Use {TamanhoMinimoDaSenha} caracteres ou mais.";
        }

        if (senha.Distinct().Count() < 6)
        {
            return "Use uma senha com mais caracteres diferentes.";
        }

        int tipos = new[] { senha.Any(char.IsLower), senha.Any(char.IsUpper), senha.Any(char.IsDigit), senha.Any(c => !char.IsLetterOrDigit(c)) }.Count(t => t);
        return senha.Length >= 24 || tipos >= 3 ? null : "Misture minúsculas, maiúsculas, números e símbolos (pelo menos três), ou use 24 caracteres ou mais.";
    }

    /// <summary>O <c>key_id</c> do contrato: os 16 primeiros hex do SHA-256 do DER da SubjectPublicKeyInfo.</summary>
    public static string KeyId(ECDsa chave) => Convert.ToHexStringLower(SHA256.HashData(chave.ExportSubjectPublicKeyInfo()))[..16];

    /// <summary>Cria a chave de conteúdo deste PC (nunca sobrescreve). Devolve o <c>key_id</c>.</summary>
    public static string CriarChave(string senha)
    {
        if (ProblemaDaSenha(senha) is { } problema)
        {
            throw new InvalidOperationException(problema);
        }

        if (File.Exists(ArquivoDaPrivada) || File.Exists(ArquivoDaPublica))
        {
            throw new InvalidOperationException($"Já existe uma chave em {PastaDasChaves}: nada foi sobrescrito.");
        }

        using var chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var parametros = new PbeParameters(PbeEncryptionAlgorithm.Aes256Cbc, HashAlgorithmName.SHA256, IteracoesDaSenha);
        Directory.CreateDirectory(PastaDasChaves);
        File.WriteAllText(ArquivoDaPrivada, chave.ExportEncryptedPkcs8PrivateKeyPem(senha, parametros) + "\n", Encoding.ASCII);
        File.WriteAllText(ArquivoDaPublica, chave.ExportSubjectPublicKeyInfoPem() + "\n", Encoding.ASCII);
        return KeyId(chave);
    }

    /// <summary>Abre a chave com a senha; <c>null</c> se a senha não confere.</summary>
    public static ECDsa? AbrirChave(string senha)
    {
        string pem = File.ReadAllText(ArquivoDaPrivada, Encoding.ASCII);
        var chave = ECDsa.Create();
        try
        {
            chave.ImportFromEncryptedPem(pem, senha);
            return chave;
        }
        catch (CryptographicException)
        {
            chave.Dispose();
            return null;
        }
    }

    /// <summary>O SHA-256 (hex) do JCS do manifesto: o que a tela mostra e o que é assinado.</summary>
    public static string HashDoManifesto(JsonObject manifesto) =>
        Convert.ToHexStringLower(SHA256.HashData(Jcs.Canonicalizar(Encoding.UTF8.GetBytes(manifesto.ToJsonString()))));

    /// <summary>ES256 sobre o JCS (P1363, base64url sem padding) → o envelope <c>{manifesto, assinaturas}</c>.</summary>
    public static JsonObject Assinar(JsonObject manifesto, ECDsa chave)
    {
        byte[] canonico = Jcs.Canonicalizar(Encoding.UTF8.GetBytes(manifesto.ToJsonString()));
        byte[] assinatura = chave.SignData(canonico, HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation);
        if (!chave.VerifyData(canonico, assinatura, HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation))
        {
            throw new InvalidOperationException("A assinatura feita não confere: nada foi enviado.");
        }

        string base64url = Convert.ToBase64String(assinatura).TrimEnd('=').Replace('+', '-').Replace('/', '_');
        return new JsonObject
        {
            ["manifesto"] = manifesto.DeepClone(),
            ["assinaturas"] = new JsonArray(new JsonObject { ["key_id"] = KeyId(chave), ["alg"] = "ES256", ["assinatura"] = base64url }),
        };
    }

    /// <summary>
    /// O manifesto do Portal é desta pasta agora: tipo pasta, os mesmos arquivos (caminho, SHA-256, tamanho) e a mesma
    /// entrada do <c>automation.yaml</c>. Senão, <see cref="InvalidOperationException"/> com o que não bate.
    /// </summary>
    public static void ConferirComAPasta(JsonObject manifesto, string pasta)
    {
        if (manifesto["tipo"]?.GetValue<string>() != "pasta" || manifesto["pacote"] is not null)
        {
            throw new InvalidOperationException("O Portal mandou assinar algo que não é uma pasta.");
        }

        RodadasLocais.ConferirComOAssinado(pasta, manifesto["arquivos"] as JsonArray);
        RodadasLocais.ComandoLocal doYaml = RodadasLocais.Montar(pasta);
        RodadasLocais.ComandoLocal doManifesto = RodadasLocais.MontarDaEntrada(pasta, manifesto["entrada"] as JsonObject);
        if (!doYaml.Argumentos.SequenceEqual(doManifesto.Argumentos))
        {
            throw new InvalidOperationException("A entrada que o Portal mandou assinar não é a do automation.yaml desta pasta.");
        }
    }
}

/// <summary>A caixa da senha da chave (nativa: a senha nunca passa pela página).</summary>
internal sealed class CaixaDaSenha : Form
{
    private readonly TextBox _senha = new() { UseSystemPasswordChar = true, Width = 420 };
    private readonly TextBox _repetir = new() { UseSystemPasswordChar = true, Width = 420 };
    private readonly Label _aviso = new() { AutoSize = true, ForeColor = Color.FromArgb(0xB4, 0x23, 0x18), MaximumSize = new Size(440, 0) };
    private readonly bool _criar;

    private CaixaDaSenha(string titulo, string texto, bool criar)
    {
        _criar = criar;
        Text = titulo;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        StartPosition = FormStartPosition.CenterParent;
        MinimizeBox = false;
        MaximizeBox = false;
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        Font = new Font("Segoe UI", 10f);
        var corpo = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, Padding = new Padding(16), WrapContents = false };
        corpo.Controls.Add(new Label { Text = texto, AutoSize = true, MaximumSize = new Size(440, 0), Margin = new Padding(0, 0, 0, 12) });
        corpo.Controls.Add(new Label { Text = criar ? "Senha nova da chave" : "Senha da chave de assinatura", AutoSize = true });
        corpo.Controls.Add(_senha);
        if (criar)
        {
            corpo.Controls.Add(new Label { Text = "Repita a senha", AutoSize = true, Margin = new Padding(0, 8, 0, 0) });
            corpo.Controls.Add(_repetir);
        }

        corpo.Controls.Add(_aviso);
        var botoes = new FlowLayoutPanel { FlowDirection = FlowDirection.RightToLeft, AutoSize = true, Width = 440, Margin = new Padding(0, 12, 0, 0) };
        var ok = new Button { Text = criar ? "Criar a chave" : "Assinar", AutoSize = true, DialogResult = DialogResult.None };
        var cancelar = new Button { Text = "Cancelar", AutoSize = true, DialogResult = DialogResult.Cancel };
        ok.Click += (_, _) => Confirmar();
        botoes.Controls.Add(ok);
        botoes.Controls.Add(cancelar);
        corpo.Controls.Add(botoes);
        Controls.Add(corpo);
        AcceptButton = ok;
        CancelButton = cancelar;
    }

    public string Senha => _senha.Text;

    public void Avisar(string texto) => _aviso.Text = texto;

    private void Confirmar()
    {
        if (_criar)
        {
            if (AssinaturaDaPasta.ProblemaDaSenha(_senha.Text) is { } problema)
            {
                Avisar(problema);
                return;
            }

            if (_senha.Text != _repetir.Text)
            {
                Avisar("As duas senhas não são iguais.");
                return;
            }
        }
        else if (_senha.Text.Length == 0)
        {
            Avisar("Digite a senha.");
            return;
        }

        DialogResult = DialogResult.OK;
    }

    /// <summary>Pede a senha; <c>null</c> se a pessoa cancelou.</summary>
    public static string? Pedir(IWin32Window dono, string titulo, string texto, bool criar, string? aviso = null)
    {
        using var caixa = new CaixaDaSenha(titulo, texto, criar);
        if (aviso is not null)
        {
            caixa.Avisar(aviso);
        }

        return caixa.ShowDialog(dono) == DialogResult.OK ? caixa.Senha : null;
    }
}
