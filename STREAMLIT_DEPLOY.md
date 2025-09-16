# 🚀 Guia de Deploy no Streamlit

## Configuração da API Key (Secrets)

Para fazer o deploy da aplicação no Streamlit Community Cloud, você precisa configurar a API key do OpenAI como um "secret".

### No Streamlit Community Cloud:

1. Acesse seu app no [Streamlit Community Cloud](https://streamlit.io/cloud)
2. Vá em **Settings** > **Secrets**
3. Adicione o seguinte conteúdo:

```toml
OPENAI_API_KEY = "sk-your-actual-openai-api-key-here"
```

### Para desenvolvimento local:

1. Crie um arquivo `.streamlit/secrets.toml` na raiz do projeto (já criado)
2. Substitua `"your_openai_api_key_here"` pela sua chave real do OpenAI
3. **IMPORTANTE**: Nunca commite este arquivo com a chave real!

### Arquivos necessários:

- `test_app_seo.py` - Aplicação principal
- `requirements.txt` - Dependências
- `.streamlit/secrets.toml` - Configuração local (não committar com chave real)

### Como obter a API Key:

1. Acesse [OpenAI API Keys](https://platform.openai.com/api-keys)
2. Faça login na sua conta OpenAI
3. Clique em "Create new secret key"
4. Copie a chave gerada (formato: sk-...)
5. Cole na configuração de secrets

## ✅ Funcionalidades da Aplicação:

- **ChatGPT Integrado**: Sempre ativo via secrets
- **Sistema de 3 Tentativas**: Garante qualidade nos ranges de caracteres
- **Processamento em Chunks**: Otimiza uso da API
- **Relatório Detalhado**: Mostra tentativas e métricas do ChatGPT
- **Interface Simplificada**: Sem necessidade de inserir API key

## 🎯 Ranges de Caracteres:

- **Título SEO**: 30-50 caracteres
- **Meta Description**: 130-150 caracteres

O sistema faz até 3 tentativas para garantir que os textos estejam nos ranges corretos!
