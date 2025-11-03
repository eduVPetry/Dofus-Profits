# 🪙 Dofus Profits

[![CI](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml/badge.svg)](https://github.com/eduVPetry/Dofus-Profits/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/github/license/eduVPetry/Dofus-Profits)](./LICENSE)

**Dofus Profits** é uma ferramenta de linha de comando (CLI) que auxilia jogadores do jogo **Dofus** a calcular o **lucro de equipamentos** com base nos preços de recursos e receitas.  
Ela permite visualizar, atualizar e comparar valores de equipamentos e recursos em diferentes servidores — tudo de forma prática pelo terminal.

---

## ⚙️ Pré-requisitos

- Python **3.10+**
- `pip` (gerenciador de pacotes do Python)

---

## 📦 Instalação das Dependências

O projeto utiliza o arquivo `requirements.txt` para listar as dependências necessárias.

```bash
# Clone o repositório
git clone https://github.com/eduVPetry/Dofus-Profits.git
cd Dofus-Profits

# Crie um ambiente virtual (opcional, mas recomendado)
python -m venv .venv
source .venv/bin/activate   # Linux/macOS
.venv\Scripts\activate      # Windows

# Instale as dependências
pip install -r requirements.txt
```

---

## ▶️ Execução

Para iniciar o programa:

```bash
python main.py
```

O menu principal será exibido no terminal, permitindo selecionar o servidor, visualizar e atualizar preços de recursos e calcular lucros de equipamentos.

---

## 📁 Estrutura do Projeto

```text
Dofus-Profits/
├── src/
│   ├── config.py        # Carregamento e salvamento de configurações
│   ├── io_utils.py      # Funções de entrada e saída
│   ├── logic.py         # Regras de cálculo e processamento
│   ├── mailer.py        # Envio de notificações
│   ├── scraping.py      # Extração de preços e dados
│   ├── ui.py            # Interface de linha de comando
│   └── dofus_types.py   # Tipos e dataclasses usados pelo sistema
├── typings/             # Tipos auxiliares e stubs
├── config/              # Arquivos de configuração YAML
├── requirements.txt     # Dependências do projeto
├── pyproject.toml       # Configuração de linting (Ruff)
├── .pre-commit-config.yaml  # Hooks locais de qualidade
└── .github/workflows/   # Workflows de CI (GitHub Actions)
```

---

## 🧹 Desenvolvimento

O projeto utiliza ferramentas modernas de qualidade de código:

### 🔍 Linting e formatação
```bash
# Verificar o código
ruff check .

# Corrigir automaticamente problemas simples
ruff check . --fix

# Formatar o código
ruff format .
```

### 🪶 Hooks automáticos (pre-commit)
Os hooks são executados automaticamente antes de cada commit, garantindo consistência:

```bash
# Instalar o pre-commit (apenas uma vez)
pre-commit install

# Executar manualmente em todos os arquivos
pre-commit run --all-files
```

---

## 🧠 Futuras Melhorias
- Adicionar testes automatizados (pytest)
- Suporte a múltiplos idiomas (PT/EN)

---

## 📜 Licença
Este projeto é distribuído sob a licença [MIT](./LICENSE).

---

## 💡 Créditos
Desenvolvido por **Eduardo Petry** — Bacharel em Ciência da Computação (UFSC).  
Inspirado pela economia do universo de *Dofus*.
