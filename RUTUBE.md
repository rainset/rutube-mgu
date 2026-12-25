# Сборка RuTube 0.1.0

Из корня проекта с Python 3 и Node.js выполните следующие команды. Для проверки медиадорожек нужны ffmpeg и ffprobe. Скрипт проверяет контрольные суммы двух исходных архивов. Если исходный релиз обновился и файл исчез, нужна сохранённая копия именно этой версии.

```sh
mkdir -p dist
curl -fL 'https://github.com/JustAnotherPU/ridetube/releases/download/catalog/jap-ridetube-d@0.5.15.tgz' -o dist/upstream-service.tgz
curl -fL 'https://github.com/JustAnotherPU/mgu-apps/releases/download/catalog/jap-node22%4022.23.4.tgz' -o dist/jap-node22@22.23.4.tgz
python3 tools/rutube_store.py dist/upstream-service.tgz
node native/rain-rutube-d/test/test_rutube.js
python3 -I native/rain-rutube-d/test/test_rutube.py
node kit/tools/test_ridetube.js
```

Каталог и приложения находятся в `dist/release-0.1.0/`. Пакет приложения не включает BMW SDK. Сборка сервиса повторно использует декодер и архив yt-dlp из RideTube 0.5.15. [Исходники декодера](native/ytdec), [сборка yt-dlp](native/rain-rutube-d/tools/build_pyz.sh), [исходники Node.js 22.23.4](https://github.com/nodejs/node/tree/v22.23.4).

Для обновления поднимите версии изменённых компонентов в манифестах и константу VERSION сервиса. Сохраните идентификаторы. Выпустите новые архивы и обновите catalog.json в релизе с тегом catalog по [правилам MGU Store](https://github.com/robertnisipeanu/mgu-store/blob/main/docs/PUBLISHING.md). Сначала проверьте доступность файлов и SHA-256, затем обновите каталог.

## Проверка на стоянке

1. Проверьте версии обоих компонентов и доступ в интернет. В поиске RUTUBE выберите короткую открытую запись.
2. После загрузки проверьте синхронность звука и изображения, паузу, перемотку, возврат к выдаче и продолжение просмотра.
3. Для отчёта об ошибке укажите прошивку, название ролика и текст ошибки. Не публикуйте персональные данные, токены и журналы без проверки.

Поддерживаются MPEG-TS без шифрования и разрывов, H.264 и AAC-LC. Лимит подготовки одной записи около 384 МиБ, резерв свободного места 256 МиБ. Формат ответов внешнего сервиса может измениться.
