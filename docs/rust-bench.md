# Сравнение RuTube 0.1.8 и 0.2.0 на Mac

Сравнивались служба 0.1.5 из предыдущего пакета и локальная 0.2.0. Сеть и отрисовка экрана исключены. Цифры не предсказывают время появления изображения в автомобиле.

| Сценарий | Прежняя версия | 0.2.0 |
| --- | ---: | ---: |
| Запуск обработчика до hello | 38,84 мс | 36,59 мс |
| Шесть запросов, включая первый запуск Rust | 9,57 мс | 9,60 мс |
| Сумма RSS процессов после запросов | 60,69 МиБ | 54,80 МиБ |
| Подготовка первого фрагмента, отдельный процесс | 39,55 мс | 4,33 мс |
| Подготовка всех 66 секунд с запуском процесса | 59,92 мс | 11,73 мс |
| RSS обработчика после 32 секунд записи | 25,22 МиБ | 4,61 МиБ |

В первых трёх строках учтён мост Node.js. Его ответ hello не включает инициализацию дочернего процесса. Отдельно ядро Rust обработало шесть запросов за 5,99 мс и заняло 7,91 МиБ. Сумма RSS может повторно учитывать общие страницы памяти. Разница во времени обработки запросов всей службой мала относительно разброса измерений.

Медианы 11 проходов для страниц и 7 для видео после одного прогрева. Порядок версий чередовался. Использован одинаковый снимок главной, каталога, Shorts, детского раздела, эфиров и поиска BMW. Проверены идентификаторы и порядок выдачи. Для теста видео ffmpeg создаёт запись H.264/AAC 640×360, 25 кадров/с. Проверяются индекс ytdec и форматы обеих дорожек. Это время подготовки локальных сегментов без декодирования и вывода звука.

## Повторение из корня проекта

Нужны Node.js, Python 3, Cargo, ffmpeg и ffprobe. Новый снимок сайта может дать другие результаты. Для сравнения обе версии используют одни файлы.

```sh
set -e
d=native/rain-rutube-d
b=dist/rust-bench
mkdir -p "$b/old"
curl -fsSL 'https://github.com/rainset/rutube-mgu/releases/download/catalog/rain-rutube-d@0.1.5.tgz' -o "$b/old.tgz"
echo "f435a8dc7e248264b0c11a612874b3d3abbf5af86e04d4cf49d71c50749306cf  $b/old.tgz" | shasum -a 256 -c -
tar -xzf "$b/old.tgz" -C "$b/old" files
curl -fsSL https://rutube.ru/ -o "$b/home.html"
curl -fsSL https://rutube.ru/categories/ -o "$b/catalog.html"
for key in kids live; do curl -fsSL "https://rutube.ru/feeds/$key/" -o "$b/$key.html"; done
curl -fsSL 'https://rutube.ru/api/search/video/?format=json&query=BMW' -o "$b/search.json"
cargo build --locked --manifest-path "$d/rust/Cargo.toml" --release --features fixtures
cp "$d/rust/target/release/rutube-core" "$d/rust/target/release/ru-test"
cargo build --locked --manifest-path "$d/rust/Cargo.toml" --release
python3 "$d/test/bench.py"
python3 "$d/test/bench_video.py"
RU_TEST_CORE="$d/rust/target/release/ru-test" node "$d/test/test_ru_stream.js"
```
