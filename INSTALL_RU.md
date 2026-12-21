# Обновление Oil Market Intelligence

Для logileon/ai_market_intelligence, ветка main. Архив содержит только изменения.
Распакуйте в корень локального клона, рядом с app.py. Сохраните структуру .github/workflows и tests.
В PowerShell из корня проекта с установленными зависимостями:

    python -m unittest discover -s tests -v
    git add update_data.py .github/workflows/update.yml tests/test_refresh_policy.py
    git diff --cached --stat
    git commit -m "Separate refresh jobs and add EIA spot fallback"
    git push

Перед commit проверьте, что нет посторонних изменений. INSTALL_RU.md добавлять не требуется.
Если используете веб-интерфейс GitHub, замените два существующих файла по указанным путям через Edit и добавьте tests/test_refresh_policy.py через Add file. Сначала обновите Python, затем YAML.
Не загружайте ZIP как файл репозитория.

В Settings → Secrets and variables → Actions добавьте EIA_API_KEY от https://www.eia.gov/opendata/register.php для цен. Без ключа работает FRED. Существующий NEWSAPI_KEY оставьте в Secrets. Не публикуйте ключи в файлах.
В Actions → Update market data → Run workflow выберите main и all. После тестов проверьте коммит и даты в Sources & data quality. Старый запуск повторять не нужно.
Время UTC: news каждые 6 часов, prices 23:32, steo 19:43 с 5 по 18 число каждого месяца, history 03:38 второго числа каждого месяца. history перечитывает 5 лет цен. Любой режим доступен вручную.
При сбое архива STEO запустите steo вручную после восстановления доступа. При полном отказе отдельного задания оно остаётся красным, другие задания работают независимо. Проверяйте предупреждения и фактическую дату каждой серии. Успешная загрузка не гарантирует новых наблюдений. При отклонении push запустите новый workflow на свежей main.
Для отката верните прежние версии двух изменённых файлов и удалите новый тест. Базу и архив Excel заменять не требуется.
