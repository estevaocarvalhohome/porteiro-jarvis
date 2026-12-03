# FaceID Jarvis

Repositório do app do **FaceID Jarvis**: um painel dentro do Home Assistant
para cadastrar o desafio falado (reconhecimento facial) do porteiro Hikvision.

## O que é

Um add-on local do Home Assistant (com **ingress** — vira um painel no menu
lateral) que é a **fonte única da verdade** do cadastro:

- **Por pessoa:** pergunta (texto + voz), respostas aceitas (várias), limiar de
  validação e a frase de sucesso (texto + voz).
- **Rostos:** cadastra/remove rostos no **CodeProject.AI** (com botão para tirar
  a foto **na hora**, direto do porteiro).

O daemon do Jarvis (`porteiro-auto.py`, roda no PC do Hermes) consome
`GET /api/pessoas` a cada desafio — mexe na página, o daemon obedece sem reiniciar.

## Instalação (Home Assistant)

1. **Configurações → Add-ons → Loja de add-ons → ⋮ → Repositórios**
2. Cole: `https://github.com/estevaocarvalhohome/porteiro-jarvis`
3. Instale **Porteiro — Desafio Falado** e, em *Configuração*, preencha:
   - `codeproject_url` — ex.: `http://192.168.15.5:32168`
   - `cam_url` — ex.: `http://192.168.15.230`
   - `cam_user` / `cam_pass` — credencial do porteiro (a senha fica só no
     add-on, **nunca** no repositório)
   - `daemon_url` — ex.: `http://192.168.15.5:9999` (endpoint do daemon)
   - `tts_engine` — ex.: `tts.google_ai_tts`
4. Inicie o add-on. Ele aparece no menu lateral como **Porteiro**.

## API (consumida pelo daemon)

| Método | Rota | Para que |
|---|---|---|
| GET | `/api/pessoas` | Config completa (fonte da verdade) |
| PUT | `/api/pessoas/{nome}` | Cria/atualiza uma pessoa |
| DELETE | `/api/pessoas/{nome}` | Remove |
| GET | `/api/rostos` | Lista os rostos do CodeProject.AI |
| POST | `/api/rostos/{nome}/snapshot` | Tira foto agora e cadastra |
| POST | `/api/rostos/{nome}/upload` | Cadastra a partir de um arquivo |
| DELETE | `/api/rostos/{nome}` | Remove o rosto |
| POST | `/api/rostos/{nome}/testar` | Testa o reconhecimento ao vivo |
| POST | `/api/previa` | Devolve o MP3 de uma fala (ouvir no navegador) |
| POST | `/api/teste` | Dispara o desafio no daemon |
| GET | `/api/saude` | Diagnóstico |

A porta **8099/tcp** é publicada para o daemon alcançar a API fora do ingress.

## Estrutura

```
repository.yaml              # metadados do repositório de add-ons
porteiro_desafio/
├── config.yaml              # manifesto do add-on (ingress, opções, schema)
├── Dockerfile
├── requirements.txt
├── run.sh
└── app/
    ├── main.py              # FastAPI: UI + API
    └── static/index.html    # painel (vanilla JS)
```

## Segurança

- Nenhuma senha no repositório: `cam_pass` é uma opção do add-on (Supervisor).
- A abertura da porta **não** mora aqui — quem destranca é a automação do HA,
  disparada pelo evento `porteiro_desafio_aprovado` quando o desafio é vencido
  (trava de contexto preservada).
