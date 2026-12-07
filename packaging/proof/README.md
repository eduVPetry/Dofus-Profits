# Teste de empacotamento (Fase 9)

Um programa mínimo, separado do Dofus Profits, para responder a uma pergunta antes da janela para jogadores (`docs/IMPLEMENTATION_PLAN.md`, §7): **uma janela PySide6 que usa o Tesseract, empacotada com o PyInstaller, roda num computador sem Python e sem Tesseract instalados?**

Ao abrir, o programa desenha um título de item (`Machado Vôr'Om`) e um preço (`1.500`), salva as imagens numa pasta com acento, lê de volta e passa pelo Tesseract com as mesmas configurações do programa. Cada verificação aparece como **OK** ou **FALHOU**, e a última linha diz **TUDO CERTO** ou **HÁ FALHAS**.

O Tesseract e os modelos de inglês e português vão **dentro** da pasta gerada.

## Windows

### 1. Gerar (no computador com Python)

Precisa do Python 3.15 e do Tesseract com o modelo de português, como no README principal. Na pasta do projeto, no PowerShell:

```powershell
py -3.15 -m venv packaging\proof\.venv
packaging\proof\.venv\Scripts\python -m pip install -r packaging\proof\requirements.txt
packaging\proof\.venv\Scripts\python packaging\proof\build.py
```

Esse ambiente é só do teste, separado do `.venv` do programa. O Tesseract é procurado no `PATH`; se não estiver, use `--tesseract "C:\caminho\do\Tesseract-OCR"`.

O resultado é a pasta `packaging\proof\out\dist\DofusProfitsProof`. Ela não é versionada.

### 2. Testar (num Windows sem Python e sem Tesseract)

O teste só vale num Windows **sem** Python e **sem** Tesseract instalados; no computador onde foi gerado, ele passaria de qualquer jeito. Opções:
- outro computador;
- a **Área Restrita do Windows** (Windows Sandbox), um Windows limpo que é descartado ao fechar. Existe nas edições Pro, Enterprise e Education e precisa ser ativada em *Recursos do Windows*.

Passos:
1. Compacte a pasta `DofusProfitsProof` inteira num `.zip` e copie para o outro Windows.
2. Extraia e abra `DofusProfitsProof.exe`.
3. Se aparecer "O Windows protegeu o computador", clique em **Mais informações** → **Executar assim mesmo**. Anote se apareceu: é um dos riscos do plano (programa sem assinatura).

### 3. O que relatar

- O texto da janela (pode copiar com Ctrl+A, Ctrl+C).
- Se o aviso do Windows apareceu.
- O tamanho da pasta e do `.zip`.

## Linux

### Para distribuir: dentro de um contêiner Debian 12

O programa gerado só roda em sistemas com uma `glibc` igual ou mais nova que a do sistema onde foi gerado: gerado no Fedora 45, exige a 2.44. Por isso a versão para distribuir é gerada num contêiner **Debian 12** (glibc 2.36, Tesseract 5.3), com o Podman ou o Docker:

```bash
packaging/proof/linux/build.sh
packaging/proof/out/dist-linux/DofusProfitsProof/DofusProfitsProof --self-test
```

O script usa o Podman se estiver instalado, senão o Docker (`CONTAINER_ENGINE=docker` força o Docker). A imagem só é criada se as verificações passarem dentro do contêiner. O Python 3.15 é instalado pelo `uv` dentro dele: o Debian 12 não o tem.

**Roda em:** sistemas com glibc 2.36 ou mais nova (Debian 12, Ubuntu 23.04, Fedora 37, ou mais novos). **Não roda** no Ubuntu 22.04 (glibc 2.35). O próprio Qt não desce disso: o PySide6 6.12 exige a glibc 2.34.

**Precisa do sistema** só o que todo desktop tem: as bibliotecas gráficas (`libGL`, `libEGL`, que dependem do driver de vídeo e por isso não vão junto) e fontes. O Tesseract e o Python vão dentro.

### Para testar só nesta máquina

```bash
uv venv --python 3.15 packaging/proof/.venv
uv pip install --python packaging/proof/.venv -r packaging/proof/requirements.txt
packaging/proof/.venv/bin/python packaging/proof/build.py
packaging/proof/out/dist/DofusProfitsProof/DofusProfitsProof              # janela
packaging/proof/out/dist/DofusProfitsProof/DofusProfitsProof --self-test  # só o texto, sem janela
```

## Verificação do código

O `mypy` e o `deptry` do projeto ignoram `packaging/`: o PySide6 e o PyInstaller não são dependências do programa. Para conferir os tipos com o ambiente do teste:

```bash
MYPYPATH=typings .venv/bin/mypy --strict --python-version 3.15 --config-file /dev/null \
  --python-executable packaging/proof/.venv/bin/python packaging/proof/
```
