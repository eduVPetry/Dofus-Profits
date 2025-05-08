# Dofus Profits

Este projeto auxilia no cálculo de lucros de equipamentos no jogo Dofus. Ele permite a visualização e atualização de preços de recursos e equipamentos, assim como a seleção de servidores, tudo via interface de linha de comando (CLI).

## Pré-requisitos

- Python 3.6 ou superior instalado.
- `pip` para instalar dependências.

## Instalação das Dependências

O projeto utiliza um arquivo `requirements.txt` que lista as bibliotecas necessárias. Para instalar as dependências:

1. Abra um terminal (no Windows, você pode usar o **Win > cmd** ou clicar com o botão direito na pasta do projeto e selecionar "Abrir no Terminal").
2. Certifique-se de estar na pasta raiz do projeto.
   - Para ir até a pasta do projeto:
     ```bash
     cd <nome_da_pasta_do_projeto>
     ```
   - Para voltar à pasta-pai da atual:
     ```bash
     cd ..
     ```
3. Instale as dependências:
   ```bash
   pip install -r requirements.txt
   ```

## Executando o Programa

1. Abra o terminal na pasta raiz do projeto.
2. Execute o comando:
   ```bash
   python main.py
   ```
3. Siga as instruções exibidas no terminal para selecionar o servidor, calcular lucros, visualizar e atualizar recursos e equipamentos.

## Estrutura do Projeto

- `main.py`: Ponto de entrada principal do programa.
- `requirements.txt`: Lista de dependências do projeto.
- `src/`: Contém o código-fonte principal, incluindo lógicas, gerenciamento de dados, interface e arquivos de configuração.
