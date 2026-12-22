import asyncio
import sys

from puppetroid.adapter import connect


async def main():
    app, text = sys.argv[1:]
    phone = await connect("macros")
    async with phone.screen("echo") as d:
        await d.app_start(app)
        assert await d(resourceId="send").wait(timeout=20)
        await d(resourceId="field").set_text(text)
        await d(resourceId="send").click()
        assert await d(resourceId="shown", text=text).wait(timeout=20)
        print(await d(resourceId="shown").get_text())
    await phone.close()


asyncio.run(main())
