# 🪙 Dofus Profits

[![CI](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml/badge.svg)](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.15%2B-blue)](https://www.python.org/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](./LICENSE)

**Dofus Profits** é uma ferramenta de linha de comando para calcular o **lucro de craft** no *Dofus*: quanto custa produzir um item com os preços atuais dos recursos e quanto ele rende ao ser vendido no mercado.

Os preços são lidos do mercado do jogo por automação (mouse, teclado e OCR) ou digitados à mão. As receitas vêm da API pública [dofusdu.de](https://api.dofusdu.de).

> Ferramenta de uso pessoal. A automação do jogo pode violar os termos de uso do *Dofus*; use por sua conta e risco.

---

## ⚙️ Requisitos

- **Python 3.15 ou mais recente** (a CI roda os testes em 3.15, Linux e Windows). Com uma versão anterior o programa não inicia.
  - Fedora: o Python do sistema já é 3.15. Instale também `sudo dnf install python3-devel gcc`: o `evdev` (teclado no Linux, usado pelo `pynput`) é compilado na instalação.
  - Windows: instalador do [python.org](https://www.python.org/downloads/) (3.15). Se houver outras versões instaladas, crie o ambiente com `py -3.15` (abaixo).
- **Tesseract OCR**, para ler os preços da tela, com o **modelo de português** (lê os nomes dos itens com acentos):
  - Fedora: `sudo dnf install tesseract tesseract-langpack-por`
  - Debian/Ubuntu: `sudo apt install tesseract-ocr tesseract-ocr-por`
  - Windows: instalador do [UB Mannheim](https://github.com/UB-Mannheim/tesseract/wiki); em *Additional language data*, marque **Portuguese**. Adicione a pasta de instalação ao `PATH`.
  - Sem o modelo de português, o inglês é usado; os acentos são ignorados na comparação, mas a leitura dos nomes é menos confiável.
- **Linux: área de transferência.** Instale o **`xclip`** (Fedora: `sudo dnf install xclip`). Em Wayland ele é obrigatório: o jogo roda via XWayland e só cola o que está na área de transferência do X; o `wl-clipboard` sozinho não basta (o nome buscado não chega ao jogo).

Sem Tesseract, ou sem acesso a mouse, teclado e tela, o programa continua funcionando: os preços são digitados à mão (veja [Automação](#-automação)).

## 📦 Instalação

```bash
git clone https://github.com/eduVPetry/Dofus-Profits.git
cd Dofus-Profits

# Com uv (recomendado no Linux, veja abaixo)
uv venv --python 3.15 .venv
uv pip install -r requirements.txt -c constraints.txt --override overrides.txt

# Ou com pip
python3 -m venv .venv          # Linux/macOS
py -3.15 -m venv .venv         # Windows
source .venv/bin/activate      # Linux/macOS
.venv\Scripts\activate         # Windows
pip install -r requirements.txt -c constraints.txt
```

As versões testadas estão fixadas em `constraints.txt`.

**Linux com pip:** o `pyautogui` ainda exige o `python3-xlib`, um fork antigo que instala o mesmo pacote `Xlib` do `python-xlib` (usado pelo `pynput`) e sobrescreve parte dele; a automação fica indisponível ("module 'Xlib.X' has no attribute …"). O uv evita isso com `--override overrides.txt`. O pip não tem essa opção; depois de instalar, rode:
```bash
pip uninstall -y python3-xlib && pip install --force-reinstall --no-deps -c constraints.txt python-xlib
```
No Windows nenhum dos dois é instalado.

## ▶️ Uso

```bash
uv run python main.py          # com uv, sem ativar o ambiente
python main.py                 # com o ambiente ativado
```

Ao iniciar, as receitas são atualizadas pela API (no máximo uma vez a cada `api_update_hours`). Sem internet, aparece um aviso e os dados locais são usados.

| Opção | O que faz |
|---|---|
| 1. Atualizar preços e calcular lucros | Escolhe itens (por nome ou intervalo de nível), lê os preços que estão velhos e mostra custo, lucro e ROI |
| 2. Ver classificação de itens | Lista os itens de uma profissão, ordenados por lucro, nível, ROI, custo, min(venda, custo), custo/XP ou lucro×XP |
| 3. Ver preços de recursos | Lista os recursos, em ordem alfabética (sem diferenciar maiúsculas e acentos) ou por preço |
| 4. Reler preços de venda de itens | **Correção manual**: relê o preço dos itens indicados, mesmo que sejam recentes |
| 5. Reler preços de compra de recursos | Relê o preço dos recursos indicados, mesmo que sejam recentes. O nome é ajustado à grafia do catálogo (maiúsculas, acentos); nomes que não estão nele são ignorados com um aviso |
| 6 | Troca o servidor |
| 7. Leitura automática de preços | Liga ou desliga a leitura dos preços no jogo (veja Automação). Desligada, cada preço é digitado. A escolha fica salva para as próximas vezes |

Nomes de itens são digitados entre colchetes: `[Espada] [Machado]`. Preços aceitam `1500` ou `1.500`; deixe vazio para pular.

**Ctrl+C** durante uma operação volta ao menu. Os preços já obtidos continuam salvos.

### Janela (em desenvolvimento)

```bash
uv run python window.py        # com uv
python window.py               # com o ambiente ativado
```

O servidor e **Recarregar** ficam no alto; embaixo, duas abas.

**Itens** mostra a **classificação da opção 2**: escolha profissão, ordenação e intervalo de níveis (ou seu nível na profissão, nas ordenações por XP), e a tabela se atualiza na hora, com **o melhor item no topo**. Para ordenar por **Item, Nível, Preço de venda, Custo de craft, Lucro ou ROI**, clique no título da coluna: o primeiro clique põe o melhor no topo (de A a Z; o maior nível, preço de venda, lucro e ROI; o menor custo), e outro clique na mesma coluna inverte. As outras ordenações (min(venda, custo), custo/XP, lucro×XP) ficam em **Ordenar por**, que fica vazio enquanto a tabela está ordenada por uma coluna; escolher de novo a mesma ordenação inverte, como clicar de novo na coluna (o campo mostra "(invertida)"). A janela abre ordenada por lucro. Itens com cálculo incompleto e de nível desconhecido ficam em grupos separados, como no terminal.

**Recursos** mostra os preços de compra dos recursos do servidor, como a **opção 3**: clique no título **Recurso** para a ordem alfabética (sem diferenciar maiúsculas, acentos e pontuação, como a busca; também na coluna Item) ou em **Preço de compra** para ordenar do mais barato; outro clique na mesma coluna inverte. Os de preço desconhecido ficam sempre no fim.

**Digitar preços:** clique duas vezes num item (ou selecione-o e clique em **Editar preços…**) para informar o preço de venda dele e o preço de compra de cada ingrediente. Funciona como no terminal:

- cada preço é salvo assim que confirmado, com Enter (que passa ao próximo) ou ao sair do campo;
- campo vazio mantém o preço atual; os preços aceitam `1500` ou `1.500`;
- um preço inválido é recusado com uma mensagem e os outros não são afetados;
- ao fechar, o que foi digitado e não confirmado é salvo;
- o nome do item ou recurso da vez vai para a área de transferência, para colar na busca do mercado.

Ao fechar, a classificação se atualiza. A janela e o terminal podem ficar abertos juntos: cada preço salvo por um não desfaz os do outro.

**Atualizar preços…** faz a **opção 1** com o que a janela mostra: os itens da profissão e do intervalo de níveis escolhidos (nas ordenações por XP, os itens ao alcance do seu nível), depois de confirmar quantos são. Como no terminal: primeiro os itens, depois os ingredientes, mercado por mercado; os preços recentes são mantidos.

- A janela diz qual mercado abrir no jogo; clique em **Pronto** quando ele estiver aberto (ou **Parar**).
- Com **Ler preços do jogo automaticamente** marcado, a leitura começa quando você clica na janela do Dofus (veja Automação). Desmarcado, nenhum clique ou tecla é enviado e você digita os preços. É a mesma escolha da opção 7 do terminal, e fica salva.
- Os preços a digitar vêm numa **lista por mercado**, um campo por nome: os da blacklist (antes da leitura), os que não foram lidos (no fim do mercado, se você quiser) ou, com a leitura desligada, todos. Cada campo copia o nome para a busca no mercado; vazio mantém o preço atual; fechar a lista guarda o que foi digitado.
- O andamento aparece embaixo da tabela, uma linha por nome, como no terminal.
- **Parar** interrompe antes da próxima leitura, mercado ou pergunta. Clicar na janela durante a leitura também interrompe (o jogo perde o foco), assim como F8 e o canto da tela. Os preços já obtidos ficam salvos. Fechar a janela durante uma atualização para a atualização primeiro.
- Enquanto a atualização roda, o resto da janela fica bloqueado; no fim, a classificação se atualiza.

**Buscar:** cada aba tem um campo de busca que mostra só os nomes com o texto digitado, sem diferenciar maiúsculas, acentos e pontuação ("la" encontra "Lã"). A busca só muda o que é mostrado: Atualizar preços continua usando o intervalo de níveis, e um item escondido pela busca não é relido nem editado.

**Reler preços selecionados** faz as **opções 4 e 5** com o que está selecionado (Ctrl ou Shift para selecionar vários): na aba Itens, relê o preço de venda dos itens; na aba Recursos, o preço de compra dos recursos. Lê de novo mesmo os preços recentes, como no terminal, sem os ingredientes. O resto funciona como em Atualizar preços: o mercado a abrir, a lista dos que não foram lidos, Parar. A seleção continua depois da atualização.

**Todos os itens da profissão** lista também os itens que têm receita mas ainda não têm preço (é o "escolher itens por nome" das opções 1 e 4 do terminal): busque o item, selecione e clique em **Atualizar selecionados** (opção 1: o preço de venda e os dos ingredientes, mantendo os recentes) ou em **Reler preços selecionados** (opção 4). Um item atualizado continua listado, mesmo sem preço. Na janela não se digita receita: só aparecem itens com receita.

A janela ainda não atualiza as receitas pela API; o `main.py` faz isso ao iniciar.

---

## 📐 Regras de cálculo

- **Taxa de venda:** 2 % sobre o preço de venda, arredondada para cima.
  `lucro = (venda − taxa) − custo de craft`; `ROI = lucro / custo × 100`.
- **Custo de craft:** soma de `quantidade × preço` dos recursos da receita.
- **Preço de recursos e consumíveis:** o mercado mostra lotes ×1, ×10, ×100 e ×1000. Vale o **menor preço por unidade** entre os lotes lidos.
- **Preço desconhecido não é zero.** Se faltar o preço de venda, o preço de algum recurso ou a receita, o item aparece como **"cálculo incompleto"** com a lista do que falta. Nenhum custo, lucro ou ROI enganoso é mostrado.
  - Na opção 2, itens incompletos ficam num bloco separado ("Cálculo incompleto") e não entram em classificações que dependem do valor ausente. Na ordenação por nível eles aparecem no lugar normal.
  - Itens sem nível conhecido ficam num bloco "Nível desconhecido", fora de filtros e ordenações por nível.
- **Falha de leitura (OCR)** nunca é gravada e nunca substitui um preço já salvo.
- **Preço por unidade menor que 10 kamas** (recursos e consumíveis): o OCR às vezes perde dígitos ("7.000" lido como "7"), então esse preço só é aceito se **outro lote também der menos de 10 por unidade** (um 6 de verdade vem com ×10 ≈ 60). Sem essa confirmação a leitura é **suspeita**: não é gravada, não é pedida à mão, e o item fica com **cálculo incompleto** (fora das classificações) até uma leitura confiável ou um preço digitado. O preço antigo continua no arquivo, mas não é usado. Abaixo de 1 kama por unidade, vale 1.
- **Equipamentos:** vale o primeiro anúncio (o mais barato). Um preço de um dígito é tratado como falha de leitura.
- **Ordenações por XP (6 e 7)** consideram só itens até 24 níveis abaixo do seu nível na profissão.

## 🚫 Blacklist

Alguns nomes não podem ser buscados com segurança no mercado. Por exemplo, buscar "Astuto" também mostra "Astuto maior", e o primeiro resultado pode ser o item errado. Os itens em `equipment_blacklist`, `resources_blacklist` e `consumables_blacklist` (em `config/config.yaml`) **sempre têm o preço digitado à mão**. O nome é copiado para a área de transferência para facilitar a busca.

## ✏️ Opção 4: correção manual

Use a opção 4 quando um preço salvo estiver errado. Ela relê o preço de cada item indicado, mesmo que seja recente, e não envia notificações. O programa pede o mercado de cada tipo de item (equipamentos, recursos ou consumíveis), conforme o catálogo. Se a leitura falhar, o programa avisa e **mantém o preço anterior**. Como nas opções 1 e 5, os preços que não puderam ser lidos só são pedidos **depois que todos os itens do mercado foram lidos**: o programa pergunta se você quer informá-los manualmente:
- um inteiro positivo é salvo;
- deixar vazio mantém o preço anterior (ou deixa o preço desconhecido, se não havia um).

Se um item não tiver receita, as opções 1 e 4 pedem os recursos e as quantidades e salvam a receita. Uma atualização futura da API pode substituí-la.

---

## 🤖 Automação

A leitura automática de preços pode ser **ligada ou desligada na opção 7** do menu; a escolha fica salva em `config/state.yaml`. Por enquanto ela começa **ligada**; na primeira versão para jogadores começará desligada. Desligada, o programa não envia nenhum clique ou tecla ao jogo: ele diz qual mercado abrir, copia cada nome para a área de transferência (para a busca no mercado) e pede o preço. Os preços recentes continuam sendo mantidos na opção 1.

Com a leitura ligada, antes de enviar qualquer clique ou tecla, o programa:
1. **Verifica** se mouse, teclado, captura de tela, Tesseract e área de transferência estão disponíveis. Se algo faltar, lista o problema, **não envia nada** e pede os preços à mão.
2. **Espera você clicar na janela do Dofus.** Nenhuma entrada é enviada para outra janela, nem para o terminal (mesmo que o título dele contenha "Dofus"). Onde o sistema informa o processo de cada janela (Windows; KDE em Wayland), o jogo é reconhecido **só pelo processo** (`Dofus.exe`, `Dofus.x64`): outra janela com "Dofus" no título (outro terminal, uma aba do navegador) nunca é tomada pelo jogo. Se você já tiver clicado no jogo quando a automação começar, ela começa na hora.

**Para interromper** a qualquer momento:
- tecla **F8**;
- mouse no **canto superior esquerdo** da tela;
- clicar em **outra janela**: o jogo perde o foco.

A área de transferência é restaurada ao final.

| Sistema | Situação |
|---|---|
| Windows | **Testado com o jogo** (Windows 11, 2560 × 1440). O jogo é reconhecido pelo processo `Dofus.exe`, porque o título da janela do Dofus 3 não contém "Dofus". F8, o canto do mouse e a interrupção ao perder o foco funcionaram |
| Linux X11 | Suportado: detecção de janela com python-xlib. **Ainda não testado com o jogo** |
| Linux Wayland | O jogo precisa rodar via **XWayland** (no Fedora/KDE ele roda). O X continua informando o jogo como ativo mesmo com o terminal em foco, então **no KDE o foco é perguntado ao gerenciador de janelas (KWin)**: durante a automação, um pequeno script do KWin informa cada troca de foco e a posição do cursor ao programa por D-Bus, e é removido no fim. Assim o programa começa assim que você clica no jogo e **interrompe se o jogo perder o foco**, como no Windows (o processo do jogo é `Dofus.x64`). **Em outros ambientes Wayland** (GNOME e outros) não é possível saber qual janela está em foco nem onde está o cursor: o programa pede confirmação, dá 5 segundos para você clicar no jogo e não interrompe ao perder o foco nem pelo canto do mouse; use F8. Nesses ambientes o cursor pode pular para outro ponto da tela no início de um movimento. O mouse e o teclado são simulados por dispositivos virtuais do kernel (`/dev/uinput`; no Fedora o usuário já tem acesso), porque o mouse simulado pelo X não move o cursor real em Wayland. **Leitura de preços testada com o jogo** no Fedora/KDE; F8 e o canto do mouse funcionaram |

Onde não é possível saber qual janela está em foco, o programa pede confirmação e dá 5 segundos para você clicar no jogo.

**Como os preços são encontrados na tela.** Deixe o mercado aberto. O programa localiza a lista de resultados do mercado e as linhas de preço pela cor, em vez de usar posições fixas da tela: o jogo desenha a interface em tamanhos diferentes conforme o sistema (com 2560 × 1440 e escala de 125 %, ela fica 1,25 vez maior no Windows do que no Fedora). Depois de buscar, o programa espera o resultado aparecer; se nada aparecer em alguns segundos, nenhum clique é feito. Se o item abrir com o aviso "Este item não está à venda no momento", esse é o motivo informado e a janela é fechada. Depois de abrir o item, o programa **lê o título da janela do item** e confere se é o nome buscado (sem diferenciar maiúsculas, acentos e pontuação): o primeiro resultado pode ser outro item ("Astuto" também encontra "Astuto maior"). Se o título for outro ou não puder ser lido, o preço **não é gravado** e o preço anterior fica; é uma falha de leitura como as outras (as opções 1, 4 e 5 oferecem a digitação no fim do mercado). A linha mostra qual item foi aberto. O tamanho de cada lote é lido da própria linha, então lotes ausentes (por exemplo, sem ×1000) não atrapalham. Um lote sem vendedores aparece com "Nenhuma oferta" e sem o botão COMPRAR (desde uma atualização do jogo): essa linha não é lida, porque o texto poderia ser confundido com um preço.

Testado com o jogo no Fedora e no Windows a 2560 × 1440; outras resoluções e escalas ainda não foram testadas.

**Diagnóstico.** Defina `DOFUS_PROFITS_OCR_DEBUG` com uma pasta (`export DOFUS_PROFITS_OCR_DEBUG=~/ocr-debug`, ou `$env:DOFUS_PROFITS_OCR_DEBUG="C:\ocr-debug"` no PowerShell). Para cada item lido, o programa salva a captura de tela e o texto que o OCR encontrou. A captura mostra a tela inteira: não compartilhe se houver algo privado nela.

---

## 🔧 Configuração

Os arquivos ficam em `config/`:

| Arquivo | Conteúdo | Versionado |
|---|---|---|
| `config.yaml` | Servidores, profissões, intervalos de atualização (`thresholds`), blacklists | Sim. **O programa nunca o altera** |
| `local.yaml` | Suas configurações pessoais: endereços de e-mail | Não (`.gitignore`) |
| `state.yaml` | Gravado pelo programa: data da última atualização da API | Não (`.gitignore`) |

A configuração é validada ao iniciar. Se houver um problema, o programa mostra o arquivo e o motivo, e não altera nada.

### Notificações por e-mail (opcional)

A opção 1 pode avisar por e-mail quando terminar de ler mais de 20 preços.
1. Copie `config/local.example.yaml` para `config/local.yaml` e preencha `recipients`. O remetente é sempre `dofusprofits@gmail.com`.
2. Guarde a senha SMTP dessa conta (uma *senha de app* do Gmail) no chaveiro do sistema, uma vez em cada computador:
   ```bash
   keyring set dofusprofits.smtp password
   ```

Sem `local.yaml`, nenhum e-mail é enviado. Falhas no envio aparecem como aviso e não interrompem o programa.

### Onde ficam os dados

Os dados ficam na pasta `data/` do repositório, seja qual for a pasta de onde o programa é iniciado:
- `data/servers/<servidor>/`: preços;
- `data/recipes/`: receitas;
- `data/game_data/`: catálogo de itens.

**Atualizando de uma versão anterior:** até dezembro de 2026 essas pastas ficavam em `app/`. Se ainda houver dados lá, o programa não abre e diz quais pastas mover. Faça um backup (`python scripts/backup_data.py`) e mova cada pasta para `data/`:

```bash
mkdir -p data && mv app/servers app/recipes app/game_data data/      # Linux
```
```powershell
New-Item -ItemType Directory -Force data; Move-Item app\servers, app\recipes, app\game_data data\   # Windows (PowerShell)
```

Para usar outra pasta (com a mesma estrutura, incluindo `config/`), defina `DOFUS_PROFITS_DATA`:

```bash
DOFUS_PROFITS_DATA=/caminho/para/dados python main.py     # Linux
```
```powershell
$env:DOFUS_PROFITS_DATA = "C:\caminho\para\dados"; python main.py   # Windows (PowerShell)
```

### Backup

```bash
python scripts/backup_data.py                # cria ~/DofusProfits-backups/<data-hora>
python scripts/backup_data.py --dest /outro/lugar
```

O backup copia preços, receitas, catálogo e configurações, verifica cada arquivo (SHA-256) e nunca sobrescreve um backup existente. **Faça um backup antes de atualizar o programa.**

---

## 🩺 Solução de problemas

| Sintoma | Causa provável |
|---|---|
| "Erro em um arquivo de dados" ao iniciar | Arquivo JSON/YAML corrompido ou com formato inesperado. A mensagem mostra o arquivo e o problema. Corrija-o ou restaure de um backup; o programa não o altera |
| "não foi possível atualizar as receitas pela API" | Sem internet ou API fora do ar. Os dados locais são usados; nova tentativa na próxima execução |
| "A leitura automática de preços não está disponível" | Veja a lista mostrada: Tesseract fora do `PATH`, `xclip` não instalado (Linux), ou sessão Wayland sem XWayland |
| "a janela do Dofus não recebeu o foco" | Você não clicou no jogo em 30 s |
| Item com "cálculo incompleto" | Falta algum preço ou a receita. A mensagem diz qual; use as opções 1, 4 ou 5 |
| "leitura suspeita" | Um preço de um dígito sem confirmação de outro lote. Confira no jogo; se o preço estiver certo e só houver um lote, coloque o item na blacklist ou leia de novo quando houver mais lotes |
| "não encontrado (item aberto: …)" | O primeiro resultado da busca era outro item, ou o título não foi lido. Se acontecer sempre com o mesmo nome, coloque-o na blacklist. Nomes longos que quebram em duas linhas na janela do item ainda não foram testados |
| "o item não está à venda no momento" ou "nenhuma oferta em nenhum lote" | Ninguém está vendendo o item agora. Digite um preço de referência ou leia de novo depois: opção 4 para itens craftáveis, opção 5 para recursos (a opção 5 grava um preço de **compra**, mesmo que o nome seja de um equipamento) |
| Preço lido errado ou "não encontrado" com o item no mercado | Use `DOFUS_PROFITS_OCR_DEBUG` (veja [Automação](#-automação)) e confira a captura salva |
| Nenhum e-mail chega | Falta `config/local.yaml` ou a senha no chaveiro. Veja os avisos no terminal |

## ✅ Teste manual (antes de usar uma versão nova)

1. Faça um backup (`python scripts/backup_data.py`).
2. Inicie o programa e escolha o servidor. Confira se o menu aparece.
3. **Opção 5** com um recurso conhecido, com o mercado de recursos aberto:
   - clique no jogo quando pedido;
   - confira o preço lido no jogo.
4. Repita e, no meio da leitura, mova o mouse para o canto superior esquerdo:
   - deve aparecer "Automação interrompida";
   - os preços já lidos ficam salvos.
5. Repita com **F8**, e clicando no terminal durante a leitura.
6. **Opção 4** com um item cujo preço não pode ser lido, seguido de outro que pode: o programa lê os dois e só então pergunta se você quer informar o preço que faltou.
7. **Opção 2**, ordenada por lucro: itens incompletos aparecem no bloco separado.

---

## 🧹 Desenvolvimento

Para entender como o código está organizado (camadas, fluxo de uma atualização de preços, dados, glossário), veja [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (em inglês). Para contribuir (ambiente, checagens, regras do código, como enviar uma mudança), veja [`CONTRIBUTING.md`](CONTRIBUTING.md) (em inglês).

```bash
uv pip install -r requirements.txt -r dev-requirements.txt -c constraints.txt --override overrides.txt

pytest                 # testes + cobertura (mínimo de 95 %)
ruff check .           # lint
ruff format .          # formatação
mypy --platform linux . # tipos (modo strict), como no Linux
mypy --platform win32 . # o mesmo, como no Windows (o código de cada sistema só é checado assim)
deptry .               # dependências declaradas x usadas
python scripts/check_stubs.py  # typings/ x as bibliotecas instaladas
pre-commit install     # hooks antes de cada commit
```

Os testes nunca tocam os dados reais: cada teste roda numa pasta temporária (`DOFUS_PROFITS_DATA`), e a suíte falha se algum arquivo real for alterado.

**Capturas do jogo como testes.** A leitura de um item (`app/services/auto.py`) é testada com tela, mouse, teclado e relógio falsos. Para repetir uma leitura real, copie o par `.png` e `.txt` salvo por `DOFUS_PROFITS_OCR_DEBUG` para `screenshots/replay/equipamento/`, `screenshots/replay/recurso/` ou `screenshots/replay/consumivel/`. O `pytest` roda o fluxo inteiro de novo sobre a captura, com o Tesseract, e confere se a leitura é a mesma registrada no `.txt`. A pasta `screenshots/` não é versionada: as capturas mostram o chat e o nome do personagem.

```text
Dofus-Profits/
├── main.py              # Abre o menu do terminal
├── window.py            # Abre a janela
├── app/
│   ├── models/              # Dados e regras, sem tela nem jogo (cada pacote só usa os de cima; ver tests/test_layers.py)
│   │   ├── pricing.py       # Regras de preço: taxa, preço desconhecido, avaliação do item
│   │   ├── ranking.py       # Ordenações da opção 2 (tabelas de XP)
│   │   ├── names.py         # Nomes comparados sem maiúsculas, acentos e pontuação (busca e ordem)
│   │   ├── professions.py   # Tipos de item de cada profissão
│   │   ├── profession.py    # Dados de uma profissão num servidor e a classificação
│   │   ├── price_book.py    # Preços salvos (grava cada preço na hora)
│   │   ├── catalogue.py     # Catálogo do jogo: o mercado que vende cada nome
│   │   ├── dofus_types.py   # Formato dos registros salvos
│   │   ├── config.py        # Configuração (config.yaml, local.yaml, state.yaml)
│   │   ├── io_utils.py      # Leitura/gravação segura de JSON e CSV
│   │   ├── path_utils.py    # Localização dos dados
│   │   └── clock.py         # Relógio (substituível nos testes)
│   ├── views/               # O que o usuário vê: a janela e o terminal
│   │   ├── window.py        # A janela (PySide6)
│   │   ├── ranking_table.py # A tabela da classificação na janela
│   │   ├── resource_table.py # A tabela de preços de recursos na janela
│   │   ├── price_dialogs.py # Janelas para digitar preços
│   │   ├── colors.py        # Cores da janela
│   │   ├── update_log.py    # O registro da atualização na janela, linha por linha
│   │   ├── ui.py            # Leitura e validação da entrada do usuário
│   │   ├── render.py        # Formatação da saída no terminal
│   │   ├── refresh_cli.py   # Mostra no terminal o andamento da atualização
│   │   ├── terminal_options.py # As opções do menu do terminal
│   │   └── terminal_update.py  # O lado do terminal nas atualizações de preços
│   ├── controllers/         # O andamento das atualizações de preços
│   │   ├── refresh.py       # Atualização de preços (políticas das opções 1, 4 e 5)
│   │   ├── updates.py       # Passos das opções 1, 4 e 5, mercado por mercado (terminal e janela)
│   │   └── window_update.py # A atualização de preços da janela, em segundo plano
│   ├── services/            # O mundo de fora: o jogo, a API, o e-mail, a área de transferência
│   │   ├── auto.py          # Mouse, teclado, captura de tela e OCR
│   │   ├── automation.py    # Segurança da automação (foco, F8, canto do mouse)
│   │   ├── market_screen.py # Onde estão a busca, o resultado e os preços na captura
│   │   ├── market_reading.py # Texto lido -> preço (lotes, leitura suspeita)
│   │   ├── desktop.py       # Adaptador por sistema (Windows, X11, KDE em Wayland)
│   │   ├── kwin_focus.py    # Janela em foco no KDE em Wayland, perguntada ao KWin
│   │   ├── uinput_input.py  # Mouse e teclado virtuais em Wayland (/dev/uinput)
│   │   ├── display_server.py # Detecta sessão Wayland
│   │   ├── clipboard.py     # Área de transferência (xclip em Wayland)
│   │   ├── game_api.py      # Receitas e catálogo pela API
│   │   └── mailer.py        # Notificações por e-mail
├── config/              # Configuração (ver acima)
├── data/                # Seus dados: servers/, recipes/, game_data/ (não versionados; ver DOFUS_PROFITS_DATA)
├── docs/                # Auditoria do código e plano de implementação
├── scripts/             # backup_data.py (backup dos dados), check_stubs.py (checa typings/)
├── tests/
└── typings/             # Tipos das bibliotecas sem tipos nem pacote types-*: só o que o app usa, checado por scripts/check_stubs.py
```

---

## 📜 Licença
Distribuído sob a licença [GNU GPL v3](./LICENSE).

## 💡 Créditos
Desenvolvido por **Eduardo Petry**, bacharel em Ciência da Computação (UFSC).
Inspirado pela economia do universo de *Dofus*.
