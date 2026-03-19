import os
import re
import json
import asyncio
import aiohttp
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN    = os.getenv("DISCORD_TOKEN")
API_URL  = os.getenv("SITE_API_URL", "http://localhost:3000/api")
GUILD_ID = os.getenv("GUILD_ID")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

WATCH_FILE = "watched_channels.json"

def load_watched():
    if not os.path.exists(WATCH_FILE):
        return {}
    with open(WATCH_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def save_watched(data):
    with open(WATCH_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

watched = load_watched()

intents = discord.Intents.default()
intents.message_content = True
intents.messages = True

bot  = commands.Bot(command_prefix="!", intents=intents)
tree = bot.tree


# ── on_ready ──────────────────────────────────────────────────
@bot.event
async def on_ready():
    guild = discord.Object(id=int(GUILD_ID)) if GUILD_ID else None
    try:
        if guild:
            tree.copy_global_to(guild=guild)
            synced = await tree.sync(guild=guild)
        else:
            synced = await tree.sync()
        print(f"✅ {bot.user} online — {len(synced)} comando(s).")
        if watched:
            print(f"👁  Monitorando {len(watched)} canal(is): {list(watched.values())}")
    except Exception as e:
        print(f"❌ Erro ao sincronizar: {e}")


# ── on_message ────────────────────────────────────────────────
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return

    channel_id = str(message.channel.id)
    parent_id  = str(getattr(message.channel, "parent_id", None) or "")

    is_watched     = channel_id in watched
    is_forum_child = parent_id in watched

    if not is_watched and not is_forum_child:
        return

    urls = extract_images(message)
    if not urls:
        return

    if is_forum_child:
        ref_id      = parent_id
        ref_name    = watched[parent_id]
        thread_name = getattr(message.channel, "name", "")
    else:
        ref_id      = channel_id
        ref_name    = watched[channel_id]
        thread_name = ""

    for url in urls:
        photo = {
            "discord_user":    str(message.author),
            "discord_user_id": str(message.author.id),
            "channel_id":      ref_id,
            "channel_name":    ref_name,
            "thread_name":     thread_name,
            "image_url":       url,
            "title":           message.content[:80] if message.content else "Sem titulo",
        }
        ok = await post_photo(photo)
        if ok:
            print(f"📸 Auto-salvo: {message.author} → {url[:60]}")

    await bot.process_commands(message)


# ── helpers ───────────────────────────────────────────────────
def extract_images(message):
    urls = []
    for att in message.attachments:
        if any(att.filename.lower().endswith(ext) for ext in IMAGE_EXTS):
            urls.append(att.url)
    for embed in message.embeds:
        if embed.image and embed.image.url:
            urls.append(embed.image.url)
        if embed.thumbnail and embed.thumbnail.url:
            urls.append(embed.thumbnail.url)
    for u in re.findall(r'https?://\S+', message.content or ""):
        if any(u.lower().endswith(ext) for ext in IMAGE_EXTS):
            urls.append(u)
    return list(dict.fromkeys(urls))


async def post_photo(data):
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{API_URL}/photos",
                json=data,
                timeout=aiohttp.ClientTimeout(total=8)
            ) as resp:
                return resp.status in (200, 201)
    except Exception as e:
        print(f"⚠️  Erro API: {e}")
        return False


async def delete_channel_photos(canal_id):
    """Deleta todas as fotos de um canal na API."""
    try:
        async with aiohttp.ClientSession() as session:
            # buscar fotos do canal
            async with session.get(
                f"{API_URL}/photos",
                params={"channel_id": canal_id},
                timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status != 200:
                    return 0
                photos = await resp.json()

            # deletar uma por uma
            deleted = 0
            for photo in photos:
                async with session.delete(
                    f"{API_URL}/photos/{photo['id']}",
                    timeout=aiohttp.ClientTimeout(total=8)
                ) as r:
                    if r.status == 200:
                        deleted += 1
            return deleted
    except Exception as e:
        print(f"⚠️  Erro ao deletar fotos: {e}")
        return 0


async def sync_history(channel, canal_id, channel_name, limite):
    photos = []
    try:
        if isinstance(channel, discord.ForumChannel):
            all_threads = list(channel.threads)
            async for t in channel.archived_threads(limit=100):
                all_threads.append(t)
            for thread in all_threads:
                per = max(10, limite // max(len(all_threads), 1))
                async for msg in thread.history(limit=per):
                    if msg.author.bot:
                        continue
                    for url in extract_images(msg):
                        photos.append({
                            "discord_user":    str(msg.author),
                            "discord_user_id": str(msg.author.id),
                            "channel_id":      canal_id,
                            "channel_name":    channel_name,
                            "thread_name":     thread.name,
                            "image_url":       url,
                            "title":           thread.name,
                        })
        else:
            async for msg in channel.history(limit=limite):
                if msg.author.bot:
                    continue
                for url in extract_images(msg):
                    photos.append({
                        "discord_user":    str(msg.author),
                        "discord_user_id": str(msg.author.id),
                        "channel_id":      canal_id,
                        "channel_name":    channel_name,
                        "thread_name":     "",
                        "image_url":       url,
                        "title":           msg.content[:80] if msg.content else "Sem titulo",
                    })
    except discord.Forbidden:
        return -1

    saved = 0
    for p in photos:
        if await post_photo(p):
            saved += 1
    return saved


# ── /album ────────────────────────────────────────────────────
@tree.command(
    name="album",
    description="Sincronizar fotos antigas e ativar monitoramento automatico do canal"
)
@app_commands.describe(
    canal_id="ID do canal ou forum",
    limite="Quantas mensagens antigas verificar (padrao: 200)"
)
async def album_cmd(interaction: discord.Interaction, canal_id: str, limite: int = 200):
    try:
        await interaction.response.defer(thinking=True)
    except discord.errors.NotFound:
        return

    limite = min(max(limite, 10), 1000)

    channel = bot.get_channel(int(canal_id))
    if channel is None:
        try:
            channel = await bot.fetch_channel(int(canal_id))
        except Exception:
            await interaction.followup.send(embed=discord.Embed(
                title="❌ Canal não encontrado",
                description=f"ID `{canal_id}` inválido ou sem permissão.",
                color=0xFF4444
            ))
            return

    channel_name  = getattr(channel, "name", f"canal-{canal_id[-4:]}")
    ja_monitorado = canal_id in watched

    msg = await interaction.followup.send(embed=discord.Embed(
        title="🔄 Sincronizando histórico...",
        description=f"Lendo **#{channel_name}**...",
        color=0x7C5CFC
    ))

    saved = await sync_history(channel, canal_id, channel_name, limite)

    if saved == -1:
        await msg.edit(embed=discord.Embed(
            title="❌ Sem permissão",
            description=f"O bot não consegue ler **#{channel_name}**.",
            color=0xFF4444
        ))
        return

    watched[canal_id] = channel_name
    save_watched(watched)

    embed = discord.Embed(title="✅ Pronto!", color=0x4CFC8C)
    embed.add_field(name="Canal",        value=f"#{channel_name}", inline=True)
    embed.add_field(name="Fotos salvas", value=f"**{saved}**",      inline=True)
    embed.add_field(
        name="👁 Monitoramento",
        value="Ativado agora" if not ja_monitorado else "Já estava ativo",
        inline=True
    )
    embed.add_field(
        name="ℹ️ Daqui em diante",
        value="Toda foto enviada neste canal será **automaticamente** salva no álbum.",
        inline=False
    )
    embed.set_footer(text=f"Usado por {interaction.user}")
    await msg.edit(embed=embed)


# ── /remover_canal ────────────────────────────────────────────
@tree.command(
    name="remover_canal",
    description="Remover canal do album e parar monitoramento automatico"
)
@app_commands.describe(
    canal_id="ID do canal para remover",
    apagar_fotos="Apagar tambem todas as fotos deste canal do site? (padrao: Nao)"
)
@app_commands.choices(apagar_fotos=[
    app_commands.Choice(name="Não — só parar de monitorar", value="nao"),
    app_commands.Choice(name="Sim — remover canal E todas as fotos", value="sim"),
])
async def remover_canal_cmd(
    interaction: discord.Interaction,
    canal_id: str,
    apagar_fotos: str = "nao"
):
    try:
        await interaction.response.defer(thinking=True)
    except discord.errors.NotFound:
        return

    # verificar se o canal está sendo monitorado
    if canal_id not in watched:
        await interaction.followup.send(embed=discord.Embed(
            title="⚠️ Canal não encontrado",
            description=f"O canal `{canal_id}` não está na lista de monitorados.\n\nUse `/album` primeiro para adicionar um canal.",
            color=0xFFAA00
        ))
        return

    channel_name = watched[canal_id]
    deleted_photos = 0

    # remover fotos da API se solicitado
    if apagar_fotos == "sim":
        await interaction.followup.send(embed=discord.Embed(
            title="🗑️ Removendo fotos...",
            description=f"Apagando fotos de **#{channel_name}** do site...",
            color=0xFF6644
        ))
        deleted_photos = await delete_channel_photos(canal_id)
    else:
        await interaction.followup.send(embed=discord.Embed(
            title="⏳ Removendo canal...",
            description=f"Parando monitoramento de **#{channel_name}**...",
            color=0x7C5CFC
        ))

    # remover da lista de monitorados
    del watched[canal_id]
    save_watched(watched)

    # embed de resultado
    embed = discord.Embed(title="✅ Canal removido!", color=0xFC5CF0)
    embed.add_field(name="Canal",       value=f"#{channel_name}", inline=True)
    embed.add_field(name="ID",          value=f"`{canal_id}`",     inline=True)
    embed.add_field(
        name="Monitoramento",
        value="Desativado",
        inline=True
    )

    if apagar_fotos == "sim":
        embed.add_field(
            name="🗑️ Fotos removidas do site",
            value=f"**{deleted_photos}** foto(s) apagadas",
            inline=False
        )
    else:
        embed.add_field(
            name="📸 Fotos no site",
            value="Mantidas — use `apagar_fotos: Sim` para remover também",
            inline=False
        )

    embed.set_footer(text=f"Removido por {interaction.user}")

    # editar a mensagem de progresso com o resultado
    msgs = [m async for m in interaction.channel.history(limit=5) if m.author == bot.user]
    if msgs:
        await msgs[0].edit(embed=embed)
    else:
        await interaction.followup.send(embed=embed)


# ── /canais ───────────────────────────────────────────────────
@tree.command(
    name="canais",
    description="Ver todos os canais sendo monitorados"
)
async def canais_cmd(interaction: discord.Interaction):
    if not watched:
        await interaction.response.send_message(embed=discord.Embed(
            title="📭 Nenhum canal monitorado",
            description="Use `/album canal_id:ID` para adicionar um canal.",
            color=0x7070A0
        ))
        return

    embed = discord.Embed(title="👁️ Canais monitorados", color=0x7C5CFC)
    lista = "\n".join(f"• **#{name}** — `{cid}`" for cid, name in watched.items())
    embed.description = lista
    embed.set_footer(text=f"{len(watched)} canal(is) no total")
    await interaction.response.send_message(embed=embed)


# ── iniciar ───────────────────────────────────────────────────
if __name__ == "__main__":
    if not TOKEN:
        print("❌ DISCORD_TOKEN não encontrado no .env")
    else:
        bot.run(TOKEN)