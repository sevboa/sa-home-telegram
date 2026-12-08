from sa_home_node.plugins import Plugin, ServiceContext, ServiceSpec

from sa_home_telegram.config import BotServiceConfig, TelegramConfig


async def run_telegram_bot(ctx: ServiceContext) -> bool:
    from sa_home_telegram.run import run_bot

    return await run_bot(ctx)


PLUGIN = Plugin(
    name="bot",
    config_model=BotServiceConfig,
    stand_secrets=("token",),
    sections=(("telegram", TelegramConfig),),
    services=(
        ServiceSpec(
            "telegram-bot",
            run_telegram_bot,
            process=True,
            singleton=True,
            instanced=True,
            satellites=(".guests",),
        ),
    ),
)
