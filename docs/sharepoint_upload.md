# Upload SharePoint (d-1)

Após consolidar em `data/sla_clientes/Sharepoint SLA Clientes/`, o step
`sla_clientes_sharepoint` envia **somente o arquivo de d-1** para o site:

`https://tijtexpress.sharepoint.com/sites/SLA`

Biblioteca: **Documentos Compartilhados**

| Relatório local | Pasta remota |
|---|---|
| `Ticket_e_Ressarcimento` | `Tickets – Ticket Comum e Ressarcimento` |
| `taxa_cumprimento_prazo` | `Relatório SLA` |
| `pacote_problematico` | `Insucesso na entrega` |
| `conclusao_sistema` | `Perdas` |

## Autenticação (importante)

O navegador logado **não** autentica o script.  
Microsoft **desativou** login legado SAML só com usuário/senha no SharePoint Online.

### Opção A — App confidencial (melhor para 24h)

1. Portal Azure → **Registros de aplicativo** → Novo  
2. **Certificados e segredos** → criar segredo  
3. Graph → permissão de aplicativo `Sites.ReadWrite.All` + consentimento admin  
4. `.env`:

```env
SHAREPOINT_UPLOAD_ENABLED=true
SHAREPOINT_TENANT_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
SHAREPOINT_CLIENT_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
SHAREPOINT_CLIENT_SECRET=...
```

### Opção B — Usuário/senha + Client ID (provisório)

Ainda precisa criar um app **público** no Entra:

1. Novo registro → tipo conta nesta org  
2. **Autenticação** → Allow public client flows = **Sim**  
3. Permissões delegadas Graph: `Sites.ReadWrite.All` (+ consentimento)  
4. Se a conta tiver **MFA**, este modo **falha**  
5. `.env`:

```env
SHAREPOINT_UPLOAD_ENABLED=true
SHAREPOINT_TENANT_ID=jtexpress.com.br
SHAREPOINT_CLIENT_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
SHAREPOINT_USER=usuario@jtexpress.com.br
SHAREPOINT_PASSWORD=...
```

## Dependências

```bash
pip install msal requests Office365-REST-Python-Client
```
