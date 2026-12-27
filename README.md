# NOC Monitor

![Tela de demonstração do dashboard do NOC Monitor](docs/dashboard-demo.png)

*Tela de demonstração com dados fictícios. Nenhum ativo, endereço ou categoria real aparece na imagem.*

Aplicativo desktop em Python para acompanhar a disponibilidade de ativos de rede em ambiente de missão crítica. Ele verifica periodicamente se cada equipamento responde, mostra o estado da operação em um painel único e gera um relatório de conectividade em PDF para registro e acompanhamento.

Desenvolvi esta ferramenta a partir de uma necessidade prática do meu trabalho com infraestrutura de TI: saber, sem depender de verificação manual equipamento por equipamento, o que está no ar, o que caiu e há quanto tempo.

## Funcionalidades

- **Varredura de disponibilidade** por ping, com concorrência configurável e cancelamento seguro.
- **Estado simples e direto:** respondeu, está Online; não respondeu, está Offline. Sem estado intermediário que confunda a leitura do painel.
- **Tempo de resposta** de cada ativo e médias por categoria.
- **Histórico de quedas** persistido em banco local (SQLite): última verificação, última resposta, início da indisponibilidade e quedas do dia.
- **Categorias de ativos** definidas na configuração, com pesos para o cálculo de disponibilidade ponderada.
- **Relatório "Teste de Conectividade"** em PDF (e HTML), com resumo da operação e detalhamento por categoria e por ativo, declarando quando a varredura foi parcial.
- **Relatório automático agendado** em horário configurável, com retenção de arquivos antigos.
- **Validação da configuração** antes de abrir a interface, com mensagens claras de erro e avisos de duplicidade.
- **Varredura inicial ao abrir** o programa, opcional.

## Arquitetura

O núcleo não depende da interface gráfica, o que permite testar as regras de estado, configuração, varredura e relatório de forma isolada.

| Módulo | Responsabilidade |
| --- | --- |
| `main.py` | Ponto de entrada, argumentos de linha de comando e log |
| `noc_monitor/models.py` | Modelos de domínio e regra de estado Online/Offline |
| `noc_monitor/config.py` | Carga e validação de `config.json` e `settings.json` |
| `noc_monitor/ping.py` | Execução e interpretação do ping (Windows e POSIX) |
| `noc_monitor/scanner.py` | Varredura concorrente com progresso e cancelamento |
| `noc_monitor/history.py` | Histórico em SQLite |
| `noc_monitor/report.py` | Relatório "Teste de Conectividade" em HTML e PDF |
| `noc_monitor/ui/` | Interface PySide6/Qt6 (painel, categorias e componentes) |
| `tools/check_config.py` | Validação da configuração sem abrir a interface |
| `tests/test_core.py` | Testes automatizados do núcleo |

Tecnologias: Python 3.10 ou superior, PySide6 (Qt6), qasync e ReportLab.

## Como usar

### Windows

1. Instale o Python 3.10 ou superior marcando a opção de adicioná-lo ao PATH.
2. Copie `config.example.json` para `config.json` e ajuste as categorias e os ativos da sua rede.
3. Execute `run_windows.bat` uma vez: ele prepara o ambiente virtual, instala as dependências e cria um atalho na Área de Trabalho.
4. No dia a dia, abra pelo atalho criado.

Para gerar um executável com PyInstaller, use `build_windows.bat` (dependências em `requirements-build.txt`).

### Via Python (qualquer sistema)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp config.example.json config.json   # ajuste os ativos
python main.py
```

Opções úteis:

```bash
python main.py --config caminho/para/config.json
python main.py --no-boot-scan
python tools/check_config.py
```

## Configuração

O arquivo `config.json` agrupa os ativos por categoria. Cada ativo tem um nome de exibição e um endereço IP:

```json
{
  "1 - Servidores": [
    { "name": "servidor-exemplo-01", "ip": "192.0.2.10" }
  ],
  "2 - Rede": [
    { "name": "roteador-exemplo", "ip": "198.51.100.1" }
  ]
}
```

Os endereços do exemplo são faixas reservadas para documentação; substitua pelos ativos reais da sua rede somente na sua cópia local.

O arquivo `settings.json` é opcional e fica ao lado do `config.json`. Veja `settings.example.json` para as opções: concorrência da varredura, tempo limite do ping, varredura ao abrir, horário do relatório automático, pasta de exportação, retenção de relatórios, pesos por categoria e mapas de topologia.

## Segurança da configuração

A configuração real de uma rede — nomes de ativos, endereços e categorias — é informação operacional sensível. Por isso:

- `config.json` e `settings.json` reais **não são versionados** neste repositório; o `.gitignore` já os exclui.
- O repositório traz apenas `config.example.json` e `settings.example.json`, com dados fictícios.
- Relatórios gerados e o banco de histórico também ficam fora do versionamento.

Se você for adaptar a ferramenta, mantenha essa separação: código público, configuração local.

## Testes

```bash
python -m unittest discover -s tests -v
```

Os testes cobrem a regra de estado, a interpretação da saída do ping, a validação de configuração, a varredura concorrente, o relatório e o histórico, sem depender de configuração real nem da interface gráfica.

## Autor

Gabriel Mansur — técnico de infraestrutura de TI, com atuação em redes, monitoramento e automação em Python, e estudante de Tecnologia em Segurança Cibernética.

LinkedIn: https://www.linkedin.com/in/gabriel-mansur

## Licença

Este projeto está licenciado sob a [licença MIT](LICENSE).
