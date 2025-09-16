# SEO Meta Builder — Streamlit App
# -------------------------------------------------------------
# Um app simples em Streamlit que:
# 1) Lê CSV/Excel com uma coluna de URLs
# 2) Remove duplicadas
# 3) Testa status (404, etc.)
# 4) Extrai o título do produto
# 5) Gera Title (30–50) e Meta Description (130–150) com até 3 tentativas
# 6) Mostra métricas e permite baixar Excel com: url, title, description, character count, error/valid
# -------------------------------------------------------------

import io
import re
import time
import math
import html
import urllib.parse as urlparse
from dataclasses import dataclass
from typing import List, Optional, Tuple

import pandas as pd
import requests
from bs4 import BeautifulSoup
import streamlit as st
import openai

# ------------- Config -------------
st.set_page_config(page_title="SEO Meta Builder", page_icon="🧭", layout="wide")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)
REQUEST_TIMEOUT = 12  # segundos
MAX_RETRIES_HTTP = 1   # tentativas de request além da primeira

TITLE_MIN, TITLE_MAX = 30, 50
DESC_MIN, DESC_MAX = 130, 150

# ------------- Helpers -------------

def _safe_str(x) -> str:
    try:
        if pd.isna(x):
            return ""
    except Exception:
        pass
    return str(x or "").strip()


def clean_html_tags(text: str) -> str:
    """Remove tags HTML e entidades, limpa espaços extras"""
    text = _safe_str(text)
    if not text:
        return ""
    
    # Remove tags HTML comuns
    text = re.sub(r'<[^>]+>', '', text)
    
    # Remove entidades HTML comuns
    text = html.unescape(text)
    
    # Remove quebras de linha e espaços extras
    text = re.sub(r'\s+', ' ', text).strip()
    
    return text


def normalize_url(u: str) -> str:
    u = _safe_str(u)
    if not u:
        return ""
    u = u.replace(" ", "")
    parsed = urlparse.urlparse(u if re.match(r"^https?://", u, re.I) else f"https://{u}")
    if not parsed.netloc:
        return ""  # inválida
    # Reconstrói sem fragmentos
    normalized = urlparse.urlunparse((parsed.scheme or "https", parsed.netloc, parsed.path or "/", "", parsed.query, ""))
    return normalized


def request_url(u: str) -> Tuple[int, Optional[str]]:
    """Retorna (status_code, html_text or None). Trata 404 explicitamente; outros !=200 contam como erro.
    Faz até MAX_RETRIES_HTTP extras em caso de falha transitória.
    """
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"}
    last_exc = None
    for _ in range(MAX_RETRIES_HTTP + 1):
        try:
            r = requests.get(u, headers=headers, timeout=REQUEST_TIMEOUT, allow_redirects=True)
            sc = getattr(r, "status_code", 0) or 0
            if sc == 200:
                r.encoding = r.apparent_encoding or r.encoding
                return sc, r.text
            else:
                return sc, None
        except Exception as e:
            last_exc = e
            time.sleep(0.4)
    # Falha geral (timeout, DNS etc.)
    return 0, None


def first_nonempty(*vals) -> str:
    for v in vals:
        v = _safe_str(v)
        if v:
            return v
    return ""


def domain_label(u: str) -> str:
    try:
        host = urlparse.urlparse(u).netloc
        host = host.split(":")[0]
        parts = host.split(".")
        if len(parts) >= 2:
            core = parts[-2]
        else:
            core = host
        return core.capitalize()
    except Exception:
        return "Loja"


# --------- EXTRAÇÃO DE TÍTULO/DESCRIÇÃO DA PÁGINA ---------

def extract_meta(soup: BeautifulSoup, key: str, attr: str = "property") -> str:
    tag = soup.find("meta", attrs={attr: key})
    content = _safe_str(tag.get("content")) if tag else ""
    return clean_html_tags(content)  # Limpa HTML


def extract_title_candidates(soup: BeautifulSoup) -> List[str]:
    cands = []
    # Open Graph / Twitter
    cands.append(extract_meta(soup, "og:title"))
    cands.append(extract_meta(soup, "twitter:title", attr="name"))
    # h1 comum
    h1 = soup.find("h1")
    if h1:
        cands.append(clean_html_tags(h1.get_text(strip=True)))
    # schema.org itemprop
    item_name = soup.find(attrs={"itemprop": "name"})
    if item_name:
        cands.append(clean_html_tags(item_name.get_text(strip=True)))
    # title da página
    if soup.title and soup.title.string:
        cands.append(clean_html_tags(soup.title.string))
    # remove vazios e duplicados preservando ordem
    seen = set()
    out = []
    for c in cands:
        if c and c.lower() not in seen:
            out.append(c)
            seen.add(c.lower())
    return out


def extract_desc_candidates(soup: BeautifulSoup) -> List[str]:
    cands = []
    cands.append(extract_meta(soup, "og:description"))
    cands.append(extract_meta(soup, "description", attr="name"))
    cands.append(extract_meta(soup, "twitter:description", attr="name"))
    # limpa
    seen = set()
    out = []
    for c in cands:
        c = clean_html_tags(c)  # Limpa HTML
        if c and c.lower() not in seen:
            out.append(c)
            seen.add(c.lower())
    return out


def clean_product_title(raw: str, url: str) -> str:
    """Remove sufixos de marca/loja do <title> usando separadores comuns.
    Mantém a parte mais provável do produto.
    """
    txt = clean_html_tags(raw)  # Usa a nova função de limpeza
    if not txt:
        return ""
    # Quebra por separadores comuns
    parts = re.split(r"\s*[\-|–|—|\|\»\·\•\:]+\s*", txt)
    parts = [p.strip() for p in parts if p.strip()]

    dm = domain_label(url)
    # Remove segmentos que parecem ser a loja
    parts = [p for p in parts if dm.lower() not in p.lower()]

    # Heurística: pega o segmento mais longo (geralmente é o produto)
    if parts:
        candidate = max(parts, key=len)
    else:
        candidate = txt

    # Espaços/traços extras
    candidate = re.sub(r"\s+", " ", candidate).strip()
    # Evita UPPERCASE gritando
    if len(candidate) > 4 and candidate.isupper():
        candidate = candidate.title()
    return candidate


# --------- GERAÇÃO COM CHATGPT ---------

def generate_with_chatgpt(api_key: str, product_title: str, url: str, desc_cands: List[str] = None) -> Tuple[str, str, int]:
    """
    Gera título e descrição SEO usando ChatGPT com até 3 tentativas
    Retorna (title, description, attempts) ou ("", "", attempts) se falhar
    """
    if not api_key or not product_title:
        return "", "", 0
    
    # Configura a API key
    client = openai.OpenAI(api_key=api_key)
    
    # Extrai domínio para contexto
    domain = domain_label(url)
    
    # Informações adicionais da página se disponíveis
    additional_info = ""
    if desc_cands:
        additional_info = f"\nDescrições encontradas na página: {'; '.join(desc_cands[:2])}"
    
    for attempt in range(1, 4):  # 3 tentativas
        try:
            # Prompt base otimizado para SEO brasileiro
            base_prompt = f"""
Você é um especialista em SEO e copywriting para e-commerce brasileiro. Crie títulos e descrições COMERCIAIS e PERSUASIVOS.

PRODUTO: {product_title}
LOJA: {domain}
URL: {url}{additional_info}

TAREFAS:
1. TÍTULO SEO: Entre {TITLE_MIN}-{TITLE_MAX} caracteres
2. META DESCRIPTION: Entre {DESC_MIN}-{DESC_MAX} caracteres

DIRETRIZES OBRIGATÓRIAS:
- Seja comercial e persuasivo (e-commerce brasileiro)
- Use palavras-chave relevantes para o produto
- Adicione calls-to-action atrativos
- RESPEITE os limites de caracteres rigorosamente
- Não use HTML ou marcações especiais
- Foque na conversão e venda
- Para o título, não termine o texto com nenhum tipo de pontuação. Priorize apenas as informações do produto, não adicione CTA. 
- Para a descrição, termine o texto com ponto final ou exclamação, utilize a CTA no começo da frase e utilize o nome do produto"""

            # Adiciona instruções específicas para tentativas subsequentes
            if attempt > 1:
                base_prompt += f"""

⚠️ ATENÇÃO: Esta é a tentativa {attempt}/3. A tentativa anterior não respeitou os limites de caracteres.
CRÍTICO: A META DESCRIPTION deve ter EXATAMENTE entre {DESC_MIN}-{DESC_MAX} caracteres (NÃO MENOS QUE {DESC_MIN}!).
CRÍTICO: O TÍTULO deve ter EXATAMENTE entre {TITLE_MIN}-{TITLE_MAX} caracteres.
⚠️ PROBLEMA COMUM: Descrições muito curtas (abaixo de {DESC_MIN} caracteres) - EVITE ISSO!
Conte os caracteres cuidadosamente antes de responder! Use frases completas e persuasivas."""

            prompt = base_prompt + """

FORMATO EXATO DA RESPOSTA:
TITULO: [título otimizado aqui]
DESCRICAO: [descrição otimizada aqui]
"""

            response = client.chat.completions.create(
                model="gpt-4o",
                messages=[
                    {
                        "role": "system", 
                        "content": "Você é um especialista em SEO e copywriting comercial para e-commerce brasileiro. Crie conteúdo que converta visitantes em clientes. RESPEITE RIGOROSAMENTE os limites de caracteres."
                    },
                    {"role": "user", "content": prompt}
                ],
                max_tokens=400,
                temperature=0.7 if attempt == 1 else 0.5  # Reduz temperatura nas tentativas subsequentes
            )
            
            content = response.choices[0].message.content.strip()
            
            # Extrai título e descrição da resposta
            title, description = "", ""
            
            for line in content.split('\n'):
                line = line.strip()
                if line.startswith('TITULO:'):
                    title = line.replace('TITULO:', '').strip()
                elif line.startswith('DESCRICAO:'):
                    description = line.replace('DESCRICAO:', '').strip()
            
            # Remove aspas se presentes
            title = title.strip('"\'')
            description = description.strip('"\'')
            
            # Valida tamanhos
            title_len = len(title)
            desc_len = len(description)
            
            # Verifica se está dentro dos limites
            title_ok = TITLE_MIN <= title_len <= TITLE_MAX
            desc_ok = DESC_MIN <= desc_len <= DESC_MAX
            
            if title_ok and desc_ok:
                # Sucesso! Retorna o resultado
                return title, description, attempt
            
            # Se não está no range e é a última tentativa, ajusta cortando
            if attempt == 3:
                if title and title_len > TITLE_MAX:
                    title = title[:TITLE_MAX].rsplit(' ', 1)[0] if ' ' in title[:TITLE_MAX] else title[:TITLE_MAX]
                
                if description and desc_len > DESC_MAX:
                    description = description[:DESC_MAX].rsplit(' ', 1)[0] if ' ' in description[:DESC_MAX] else description[:DESC_MAX]
                
                return title, description, attempt
                
        except Exception as e:
            if attempt == 3:  # Última tentativa
                st.error(f"Erro na API do ChatGPT (tentativa {attempt}): {str(e)}")
                return "", "", attempt
            else:
                # Continua para próxima tentativa
                time.sleep(1)  # Pausa antes da próxima tentativa
                continue
    
    return "", "", 3


# --------- GERAÇÃO DE TITLE/DESCRIPTION ---------

def gen_title_and_description(base_product: str, url: str, desc_cands: List[str], api_key: str, page_content: str = "") -> Tuple[str, str, int]:
    """
    Gera título e descrição usando ChatGPT
    Retorna (title, description, attempts)
    """
    # Sempre usa ChatGPT (API key é obrigatória via st.secrets)
    title_out, desc_out, attempts = generate_with_chatgpt(api_key, base_product, url, desc_cands)
    
    return title_out, desc_out, attempts


@dataclass
class ResultRow:
    url: str
    title: str
    description: str
    title_len: int
    desc_len: int
    status: str  # "valid" ou mensagem de erro
    attempts: int  # número de tentativas do ChatGPT


# ------------- PIPELINE PRINCIPAL -------------

def process_urls_chunk(urls_chunk: List[str], api_key: str, progress_callback=None) -> Tuple[List[ResultRow], int]:
    """
    Processa um chunk de URLs e retorna lista de ResultRow e error_count
    """
    rows: List[ResultRow] = []
    error_count = 0

    for i, u in enumerate(urls_chunk):
        status_msg = "valid"
        title_out, desc_out = "", ""
        title_len, desc_len = 0, 0
        attempts = 0

        if not re.match(r"^https?://", u):
            status_msg = "invalid url"
        else:
            sc, html_text = request_url(u)
            if sc == 404:
                status_msg = "404"
            elif sc != 200:
                status_msg = f"http_{sc or 'error'}"
            else:
                soup = BeautifulSoup(html_text, "html.parser")
                # Extrai título base
                title_cands = extract_title_candidates(soup)
                base_title = ""
                if title_cands:
                    base_title = clean_product_title(title_cands[0], u)
                # Extrai descrições base possíveis
                desc_cands = extract_desc_candidates(soup)

                # Geração com ChatGPT
                title_out, desc_out, attempts = gen_title_and_description(
                    base_title, u, desc_cands, api_key, html_text[:2000]  # Limita conteúdo para API
                )
                title_len, desc_len = len(title_out), len(desc_out)

        if status_msg != "valid":
            error_count += 1

        if not title_out and status_msg == "valid":
            status_msg = "no_title_found"
            error_count += 1

        rows.append(
            ResultRow(
                url=u,
                title=title_out,
                description=desc_out,
                title_len=title_len,
                desc_len=desc_len,
                status=status_msg,
                attempts=attempts,
            )
        )

        # Callback para atualizar progresso se fornecido
        if progress_callback:
            progress_callback(i + 1)

    return rows, error_count


def process_urls(df_in: pd.DataFrame, api_key: str, chunk_size: int = 100) -> Tuple[pd.DataFrame, dict]:
    # Determina a coluna de URLs
    url_col = None
    for candidate in ["url", "URL", "Url", "urls", "link", "Link"]:
        if candidate in df_in.columns:
            url_col = candidate
            break
    if url_col is None:
        # assume primeira coluna
        url_col = df_in.columns[0]

    df = df_in[[url_col]].copy()
    df.rename(columns={url_col: "url"}, inplace=True)

    # Normaliza e remove vazios
    df["url"] = df["url"].apply(normalize_url)
    df = df[df["url"] != ""].reset_index(drop=True)

    total_input = len(df)

    # Remove duplicadas
    df = df.drop_duplicates(subset=["url"]).reset_index(drop=True)
    duplicates_removed = total_input - len(df)

    # Divide URLs em chunks
    urls_list = df["url"].tolist()
    total_urls = len(urls_list)
    chunks = [urls_list[i:i + chunk_size] for i in range(0, total_urls, chunk_size)]
    
    st.info(f"📦 Processando {total_urls} URLs em {len(chunks)} chunks de até {chunk_size} URLs cada")

    all_rows: List[ResultRow] = []
    total_error_count = 0
    processed_urls = 0

    progress = st.progress(0.0, text="Processando URLs…")

    for chunk_idx, chunk in enumerate(chunks, 1):
        st.write(f"🔄 Processando chunk {chunk_idx}/{len(chunks)} ({len(chunk)} URLs)")
        
        def update_progress(urls_in_chunk_processed):
            nonlocal processed_urls
            current_total = processed_urls + urls_in_chunk_processed
            progress.progress(
                current_total / max(1, total_urls), 
                text=f"Processando URLs… ({current_total}/{total_urls}) - Chunk {chunk_idx}/{len(chunks)}"
            )

        # Processa o chunk atual
        chunk_rows, chunk_errors = process_urls_chunk(
            chunk, api_key, update_progress
        )
        
        # Adiciona resultados do chunk aos totais
        all_rows.extend(chunk_rows)
        total_error_count += chunk_errors
        processed_urls += len(chunk)
        
        # Pequena pausa entre chunks para evitar sobrecarga na API
        if chunk_idx < len(chunks):
            time.sleep(1)

    progress.empty()

    # Monta DataFrame final conforme especificação
    out_df = pd.DataFrame([
        {
            "url": r.url,
            "title": r.title,
            "description": r.description,
            "character count": f"title={r.title_len}; description={r.desc_len}",
            "chatgpt attempts": r.attempts if r.attempts > 0 else "N/A",
            "error/valid": r.status,
        }
        for r in all_rows
    ])

    valid_urls = len(out_df[out_df["error/valid"] == "valid"])
    
    # Calcula estatísticas das tentativas do ChatGPT
    chatgpt_urls = out_df[out_df["chatgpt attempts"] != "N/A"]
    avg_attempts = 0
    max_attempts = 0
    if len(chatgpt_urls) > 0:
        attempts_values = [int(x) for x in chatgpt_urls["chatgpt attempts"].tolist() if str(x).isdigit()]
        if attempts_values:
            avg_attempts = round(sum(attempts_values) / len(attempts_values), 1)
            max_attempts = max(attempts_values)

    metrics = {
        "total_input": total_input,
        "duplicates_removed": duplicates_removed,
        "errors": total_error_count,
        "valid": valid_urls,
        "avg_attempts": avg_attempts,
        "max_attempts": max_attempts,
        "chatgpt_used": len(chatgpt_urls),
    }

    return out_df, metrics


# ------------- UI -------------
st.title("🧭 SEO Meta Builder")
st.caption("Ferramenta profissional para gerar Title e Meta Description otimizados em massa com ChatGPT integrado.")

# Configuração interna da API (Streamlit Secrets)
try:
    api_key = st.secrets["OPENAI_API_KEY"]
    st.success("🤖 ChatGPT integrado! Gerando títulos e descrições profissionais otimizados.")
except KeyError:
    st.error("❌ API Key do OpenAI não configurada. Contacte o administrador.")
    st.stop()

# Configuração do tamanho do chunk
with st.expander("⚙️ Configurações Avançadas", expanded=False):
    chunk_size = st.number_input(
        "URLs por chunk", 
        min_value=1, 
        max_value=500, 
        value=100, 
        step=50,
        help="Quantidade de URLs processadas por vez. Chunks menores = menos tokens por chamada da API."
    )

with st.expander("Como usar", expanded=False):
    st.markdown(
        """
        **Passo a passo**
        1. **Upload**: Envie um **CSV ou Excel** com URLs (coluna pode ser `url`, `URL`, `link`, etc.).
        2. **Configure** (opcional): Ajuste "URLs por chunk" nas configurações avançadas se necessário.
        3. **Processe**: Clique em **▶️ Processar**. O sistema irá:
           - Remover URLs duplicadas
           - Dividir as URLs em chunks para otimizar o uso da API
           - Testar cada URL (404s são marcados como erro)
           - Extrair informações da página (sem HTML)
           - **Gerar títulos e descrições otimizados com ChatGPT** (até 3 tentativas por URL)
           - Validar tamanhos: Título (30-50 chars), Descrição (130-150 chars)
        4. **Baixe**: Receba Excel com resultados prontos para usar!
        
        **🤖 Sistema Inteligente**: 
        - ChatGPT integrado para conteúdo comercial, persuasivo e otimizado!
        - Sistema de 3 tentativas garante melhor qualidade nos ranges de caracteres
        - Chunks automáticos otimizam uso da API
        """
    )

uploaded = st.file_uploader("Envie um arquivo CSV ou Excel com as URLs", type=["csv", "xlsx", "xls"]) 

col_btn, _ = st.columns([1,3])
start = col_btn.button("▶️ Processar")

if start and uploaded is None:
    st.warning("Envie um arquivo antes de processar.")

if uploaded and start:
    # Lê entrada
    try:
        if uploaded.name.lower().endswith(".csv"):
            df_in = pd.read_csv(uploaded)
        else:
            # This line requires openpyxl
            df_in = pd.read_excel(uploaded, engine='openpyxl')
    except Exception as e:
        st.error(f"Não foi possível ler o arquivo: {e}")
        st.stop()

    if df_in.empty:
        st.warning("O arquivo está vazio.")
        st.stop()

    with st.spinner("Rodando o pipeline…"):
        out_df, metrics = process_urls(df_in, api_key, chunk_size)

    # Métricas
    st.subheader("Resumo do processamento")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Total de URLs inseridas", metrics["total_input"])
    m2.metric("URLs duplicadas removidas", metrics["duplicates_removed"])
    m3.metric("URLs com erro (inclui 404)", metrics["errors"])
    m4.metric("URLs válidas", metrics["valid"])

    # Métricas do ChatGPT
    m5, m6 = st.columns(2)
    m5.metric("URLs processadas com ChatGPT", metrics["chatgpt_used"])
    m6.metric("Tentativas médias do ChatGPT", f"{metrics['avg_attempts']} (máx: {metrics['max_attempts']})")

    st.divider()

    st.subheader("Pré-visualização do resultado")
    st.dataframe(out_df.head(50), use_container_width=True)

    # Gera Excel para download
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="xlsxwriter") as writer:
        out_df.to_excel(writer, index=False, sheet_name="results")
        # Formatação simples
        wb = writer.book
        ws = writer.sheets["results"]
        for idx, col in enumerate(out_df.columns):
            # largura baseada no tamanho máximo de conteúdo (limitada)
            max_len = min(60, max(out_df[col].astype(str).map(len).max(), len(col)) + 2)
            ws.set_column(idx, idx, max_len)
        ws.autofilter(0, 0, len(out_df), len(out_df.columns)-1)

    st.download_button(
        label="⬇️ Baixar Excel (results.xlsx)",
        data=buffer.getvalue(),
        file_name="results.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.success(f"🎉 Processamento concluído! Títulos e descrições otimizados profissionalmente. Tentativas médias: {metrics['avg_attempts']}")
    if metrics['max_attempts'] > 1:
        st.info(f"💡 O sistema fez até {metrics['max_attempts']} tentativas para garantir que os títulos e descrições estejam no range correto de caracteres.")

else:
    st.write("Faça upload do arquivo e clique em **Processar** para começar.")
