import requests
import json
import os
import telebot
import threading
import time
import logging
from dotenv import load_dotenv
from datetime import datetime, timedelta

# Загрузка переменных окружения из .env файла
load_dotenv()

# --- НАСТРОЙКА ЛОГИРОВАНИЯ ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("bot_log.log"),
        logging.StreamHandler()
    ]
)

# --- НАСТРОЙКИ ---
BASELINKER_API_TOKEN = os.environ.get('BASELINKER_API_TOKEN')
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID')
DELIVERY_TOPIC_ID = os.environ.get('DELIVERY_TOPIC_ID')
STOCK_TOPIC_ID = os.environ.get('STOCK_TOPIC_ID')

INVENTORY_ID = os.environ.get('INVENTORY_ID')
TARGET_WAREHOUSE_ID = os.environ.get('TARGET_WAREHOUSE_ID')

if not all([BASELINKER_API_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, DELIVERY_TOPIC_ID, STOCK_TOPIC_ID, INVENTORY_ID, TARGET_WAREHOUSE_ID]):
    logging.error("FATAL ERROR: One or more environment variables are not set. Check your .env file.")
    exit()

STOCK_THRESHOLD = 10
CHECK_INTERVAL_STOCK = 3600  # 1 час
CHECK_INTERVAL_DELIVERY = 86400  # 24 часа

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

# --- СПИСОК ИСКЛЮЧЕНИЙ SKU ---
excluded_skus = {
    'LS-7843HBK', 'LS-7843HB-BK', 'LS-7844K', 'LS-5543BK', 'LS-4050HB-BK',
    'LS-6045HBK', 'LS-4050HBK', 'LS-5045HBK', 'HD-4645BK', 'LS-7850LBK',
    'LS-5050BK', 'HD-6151SK', 'LS-7545SRK', 'HD-3745SK', 'HD-3745BK',
    'HD-4645SK', 'HD-6050BK', 'HD-6050SK', 'HD-8045SK', 'LS-7850RK',
    'HD-8045BK', 'HD-4944SK', 'HD-5444SK', 'HD-7444SK', 'HD-4845SK',
    'LD-5045HBK', 'LS-7850LGK', 'LS-7850RBK', 'LS-4050KSK', 'LS-4050KBK',
    'HD-4050GK', 'HD-3745GK', 'HD-4444K', 'HD-4444BK', 'HD-7843GK',
    'HD-5848RK', 'HD-5848LBK', 'HD-7444BK', 'HD-7444GK', 'LS-6350LK',
    'LS-6350RK', 'HN-6350LBK', 'LS-7850LK', 'LS-4745HAK', 'LD-3838K',
    'HD-4444GK', '4745BK', 'LS-7850RGK', '6350RBK', 'LS-3838K',
    'HD-5444BK', 'HD-5444GK', 'HD-4645GK', 'LS-5050K', '6545SK', '6545GK',
    'LS-6642K', 'ADL-7546XK', 'LD-4848K', 'LS-7750K', 'LS-7545BK',
    'LS-4848K', 'LS-515116K', 'LS-4949K', 'LD-4949K', 'ADL-8650GK',
    'ADL-510GK', 'ADL-8050GK', 'ADL-8145GK', 'ADL-7845GK', 'ADL-6049GK',
    'ADL-4545GK', 'LS-5745DK', 'LS-5745K', 'LS-7645K', 'LS-515118K',
    'HD-5444SK', 'HD-3745SK'
}

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---
def call_baselinker_api(method, parameters=None):
    """Выполняет запрос к Baselinker API с общей обработкой ошибок."""
    if parameters is None:
        parameters = {}
    
    headers = {'X-BLToken': BASELINKER_API_TOKEN}
    payload = {
        'method': method,
        'parameters': json.dumps(parameters)
    }

    try:
        logging.info(f"Calling Baselinker API method: {method}")
        response = requests.post("https://api.baselinker.com/connector.php", headers=headers, data=payload)
        response.raise_for_status()
        json_response = response.json()
        logging.info(f"API response for {method}: status={json_response.get('status')}")
        return json_response
    except requests.exceptions.RequestException as e:
        error_message = f"🚨 *Ошибка API Baselinker ({method}):* Не удалось выполнить запрос. Подробности: `{e}`"
        logging.error(f"API request failed for {method}: {e}")
        if TELEGRAM_CHAT_ID and DELIVERY_TOPIC_ID:
            try:
                bot.send_message(TELEGRAM_CHAT_ID, error_message, parse_mode='Markdown', message_thread_id=DELIVERY_TOPIC_ID)
            except Exception as tg_e:
                logging.error(f"Failed to send Telegram message on API error: {tg_e}")
        return None

def create_main_menu_markup():
    """Создает главную инлайн-клавиатуру с удобным расположением кнопок."""
    markup = telebot.types.InlineKeyboardMarkup()
    markup.row(
        telebot.types.InlineKeyboardButton("📦 Проверка доставок", callback_data="delivery_check"),
        telebot.types.InlineKeyboardButton("⏱️ Доставки за 3 дня", callback_data="deliveries_last_3_days")
    )
    markup.row(
        telebot.types.InlineKeyboardButton("🛒 Товары в наличии", callback_data="products_in_stock"),
        telebot.types.InlineKeyboardButton("🔥 Товары <10", callback_data="low_stock")
    )
    markup.row(
        telebot.types.InlineKeyboardButton("📜 Список исключений", callback_data="excluded_skus"),
        telebot.types.InlineKeyboardButton("🔍 Поиск по SKU", switch_inline_query_current_chat='/find_sku ')
    )
    return markup

def create_go_back_markup():
    """Создает кнопку 'Главное меню'."""
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(telebot.types.InlineKeyboardButton("🔙 Главное меню", callback_data="main_menu"))
    return markup

def create_excluded_list_markup():
    """Создает кнопки для управления списком исключений."""
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(telebot.types.InlineKeyboardButton("➕ Добавить SKU", switch_inline_query_current_chat='/exclude_sku '))
    markup.add(telebot.types.InlineKeyboardButton("➖ Удалить SKU", switch_inline_query_current_chat='/include_sku '))
    markup.add(telebot.types.InlineKeyboardButton("🔙 Главное меню", callback_data="main_menu"))
    return markup

def get_all_products_details():
    """Получает полный список товаров с SKU, EAN и т.д."""
    logging.info("Starting to fetch all products details.")
    parameters = {"inventory_id": INVENTORY_ID}
    response = call_baselinker_api("getInventoryProductsList", parameters)
    if response and response.get("status") == "SUCCESS":
        logging.info("Successfully fetched all product details.")
        return response.get("products", {})
    logging.error("Failed to fetch all products details.")
    return None

def get_stock_from_specific_warehouse():
    """Получает остатки товаров только с целевого склада."""
    logging.info(f"Starting to fetch stock from warehouse {TARGET_WAREHOUSE_ID}.")
    parameters = {
        "inventory_id": INVENTORY_ID,
        "warehouse_id": TARGET_WAREHOUSE_ID
    }
    response = call_baselinker_api("getInventoryProductsStock", parameters)
    if response and response.get("status") == "SUCCESS":
        logging.info("Successfully fetched stock from warehouse.")
        return response.get("products", {})
    logging.error("Failed to fetch stock from warehouse.")
    return None

def get_formatted_products(products_details, products_stock, threshold=None, in_stock_only=False):
    """Форматирует список товаров для отправки в Telegram, объединяя данные из двух запросов."""
    if not products_details or not products_stock:
        return "Не удалось получить данные о товарах или остатках."
    
    message_lines = []
    
    # Ключ для получения данных о складе может быть 'bl_ID' или 'fulfillment_ID'
    warehouse_key_bl = f'bl_{TARGET_WAREHOUSE_ID}'
    warehouse_key_fulfillment = f'fulfillment_{TARGET_WAREHOUSE_ID}'

    for product_id, details in products_details.items():
        try:
            sku = details.get('sku', 'N/A')
            
            stock_info = products_stock.get(str(product_id), {}).get('stock', {})
            total_stock = stock_info.get(warehouse_key_bl, 0) + stock_info.get(warehouse_key_fulfillment, 0)
            
            is_in_stock = total_stock > 0
            is_low_stock = total_stock <= STOCK_THRESHOLD
            is_excluded = sku in excluded_skus
            
            if not is_excluded:
                if in_stock_only and is_in_stock:
                    message_lines.append((sku, total_stock))
                elif threshold is not None and is_low_stock:
                    message_lines.append((sku, total_stock))
        except (ValueError, TypeError) as e:
            logging.error(f"Error processing product {product_id}: {e}")
            continue
    
    # Сортировка от большего к меньшему
    message_lines.sort(key=lambda x: x[1], reverse=True)
    
    formatted_message = ""
    if not message_lines:
        if in_stock_only:
            return "Все товары распроданы."
        else:
            return "🎉 Все товары в наличии!"

    for sku, stock in message_lines:
        formatted_message += f"`{sku}` - **{stock}**\n"
    
    return formatted_message.strip()

def get_formatted_excluded_skus():
    """Форматирует список исключений."""
    message = "*📜 Список исключений:*\n\n"
    if not excluded_skus:
        message += "Список исключений пуст."
    else:
        for sku in sorted(list(excluded_skus)):
            message += f"- `{sku}`\n"
    
    message += "\nЧтобы добавить или удалить SKU, нажмите на кнопку ниже или используйте команды:\n"
    return message

# --- ЛОГИКА ДЛЯ ДОСТАВОК (без изменений) ---

def get_delivery_data(days=14):
    """Получает данные о посылках для всех заказов за последние N дней."""
    logging.info(f"Fetching orders for the last {days} days...")
    date_from = int(time.time()) - (86400 * days)
    parameters = {
        "date_from": date_from,
        "get_unconfirmed_orders": True
    }
    response = call_baselinker_api('getOrders', parameters)
    
    if not response or response.get('status') != 'SUCCESS':
        logging.error("Failed to fetch orders.")
        return None

    orders_with_packages = []
    orders = response.get('orders', [])
    logging.info(f"Found {len(orders)} orders. Now fetching package data for each order.")
    
    for order in orders:
        order_id = order.get('order_id')
        delivery_date = order.get('date_add')
        
        packages_response = call_baselinker_api('getOrderPackages', {"order_id": order_id})
        
        if packages_response and packages_response.get('status') == 'SUCCESS':
            for package in packages_response.get('packages', []):
                if package.get('courier_package_nr'):
                    orders_with_packages.append({
                        'order_id': order_id,
                        'delivery_date': delivery_date,
                        'tracking_nr': package.get('courier_package_nr'),
                        'courier_code': package.get('courier_code'),
                        'tracking_status': package.get('tracking_status'),
                        'tracking_url': package.get('tracking_url')
                    })
        else:
            logging.warning(f"No packages or an error found for order #{order_id}")

    logging.info(f"Found {len(orders_with_packages)} deliveries in total.")
    return orders_with_packages

def check_delivery_issues(days):
    """Основная функция для проверки статусов доставки и отправки отчета."""
    logging.info(f"[{time.ctime()}] Starting scheduled delivery check for {days} days.")
    
    deliveries = get_delivery_data(days=days)
    if deliveries is None:
        logging.error("Failed to retrieve delivery data.")
        return "🚨 *Ошибка API:* Не удалось получить список доставок. Проверьте ваш API-токен."
    if not deliveries:
        logging.info(f"No deliveries found for the last {days} days.")
        return f"📦 За последние {days} дней нет доставок."

    logging.info(f"Found {len(deliveries)} deliveries to check for issues.")
    issue_deliveries = []
    
    delivered_codes = {5}
    problem_codes = {3, 6, 9, 10, 12}
    
    status_descriptions_map = {
        0: 'Неизвестно', 1: 'Курьерская этикетка создана', 2: 'Отправлено',
        3: 'Не доставлено', 4: 'Отправлено для доставки', 5: 'Доставлено',
        6: 'Возврат', 7: 'Aviso', 8: 'Ожидание в пункте', 9: 'Потеряно',
        10: 'Отменено', 11: 'В пути', 12: 'Исключение (ошибка сортировки, другое событие, жалоба)',
        13: 'Передано за границу',
    }
    
    for item in deliveries:
        status_code = int(item.get('tracking_status', 0))
        delivery_date = item.get('delivery_date')

        if delivery_date is None:
            logging.debug(f"Skipping delivery {item['tracking_nr']} due to missing date_add.")
            continue

        if status_code in delivered_codes:
            continue

        is_problem_status = status_code in problem_codes
        delivery_delay = (time.time() - delivery_date) > (86400 * 3)

        if is_problem_status or delivery_delay:
            status_text = status_descriptions_map.get(status_code, "Неизвестный статус")
            logging.info(f"Found issue with order #{item['order_id']}. Status: {status_text}, Delay: {delivery_delay}")
            
            issue_deliveries.append({
                'order_id': item['order_id'],
                'tracking_nr': item['tracking_nr'],
                'tracking_url': item['tracking_url'],
                'courier': item['courier_code'],
                'status_text': status_text,
                'status_code': status_code,
                'delay': delivery_delay
            })

    if issue_deliveries:
        report = f"📦 *Отчет о проблемных доставках за {days} дней:*\n\n"
        for item in issue_deliveries:
            delay_text = " (Задержка > 3 дней)" if item['delay'] else ""
            tracking_info = f"Трекинг: [{item['tracking_nr']}]({item['tracking_url']})" if item.get('tracking_url') else f"Трекинг: `{item['tracking_nr']}`"
            report += f"❌ *Заказ #{item['order_id']}* ({tracking_info}){delay_text}\n"
            report += f"  Курьер: {item['courier']}\n"
            report += f"  Статус: {item['status_text']} (Код: {item['status_code']})\n\n"
        logging.info(f"Report on problematic deliveries created. Found {len(issue_deliveries)} issues.")
        return report
    else:
        logging.info("All deliveries are in normal status.")
        return f"✅ *Все доставки за последние {days} дней в норме.*"

def get_delivery_list(days):
    """
    Получает полный список доставок за N дней с их статусами.
    """
    logging.info(f"Generating full delivery list for {days} days.")
    deliveries = get_delivery_data(days=days)
    if deliveries is None:
        logging.error("Failed to retrieve delivery data for list.")
        return "🚨 *Ошибка API:* Не удалось получить список доставок. Проверьте ваш API-токен."
    if not deliveries:
        logging.info(f"No deliveries found for the last {days} days.")
        return f"📦 За последние {days} дней нет доставок."
    
    status_descriptions_map = {
        0: 'Неизвестно', 1: 'Курьерская этикетка создана', 2: 'Отправлено',
        3: 'Не доставлено', 4: 'Отправлено для доставки', 5: 'Доставлено',
        6: 'Возврат', 7: 'Aviso', 8: 'Ожидание в пункте', 9: 'Потеряно',
        10: 'Отменено', 11: 'В пути', 12: 'Исключение (ошибка сортировки, другое событие, жалоба)',
        13: 'Передано за границу',
    }
    
    report_lines = []
    
    for item in deliveries:
        status_code = int(item.get('tracking_status', 0))
        status_text = status_descriptions_map.get(status_code, "Неизвестный статус")
        
        tracking_info = f"Трекинг: [{item['tracking_nr']}]({item['tracking_url']})" if item.get('tracking_url') else f"Трекинг: `{item['tracking_nr']}`"
        
        report_lines.append(
            f"**Заказ #{item['order_id']}**\n"
            f"  Курьер: {item['courier_code']}\n"
            f"  {tracking_info}\n"
            f"  Статус: {status_text}\n\n"
        )
    
    if not report_lines:
        logging.info("No deliveries with tracking information found.")
        return f"📦 За последние {days} дней нет доставок."

    report = f"📦 *Список доставок за последние {days} дней:*\n\n"
    
    return report + "".join(report_lines)

# --- ФУНКЦИЯ ДЛЯ ОТПРАВКИ ДЛИННЫХ СООБЩЕНИЙ ---
def send_long_message(chat_id, text, parse_mode, reply_markup=None, topic_id=None):
    """Разбивает длинное сообщение на несколько и отправляет их."""
    max_length = 4096
    
    first_message = None
    try:
        if len(text) <= max_length:
            first_message = bot.send_message(
                chat_id, 
                text, 
                parse_mode=parse_mode, 
                reply_markup=reply_markup, 
                message_thread_id=topic_id
            )
            return first_message
    except telebot.apihelper.ApiTelegramException as e:
        if "MESSAGE_TOO_LONG" not in str(e):
            logging.error(f"Telegram API Error: {e}")
            return None
    
    chunks = []
    current_chunk = ""
    lines = text.split('\n')
    
    if lines and lines[0].startswith("📦 *Список доставок"):
        current_chunk = lines[0] + "\n\n"
        lines = lines[1:]

    for line in lines:
        if len(current_chunk) + len(line) + 1 > max_length and line.startswith('**Заказ #'):
            chunks.append(current_chunk)
            current_chunk = line + "\n"
        else:
            current_chunk += line + "\n"
    
    chunks.append(current_chunk)

    for i, chunk in enumerate(chunks):
        if i == len(chunks) - 1:
            first_message = bot.send_message(
                chat_id, 
                chunk.strip(), 
                parse_mode=parse_mode, 
                reply_markup=reply_markup, 
                message_thread_id=topic_id
            )
        else:
            bot.send_message(
                chat_id, 
                chunk.strip(), 
                parse_mode=parse_mode, 
                message_thread_id=topic_id
            )
        time.sleep(1)
    
    return first_message


# --- ФУНКЦИИ ДЛЯ АВТОМАТИЧЕСКИХ ПРОВЕРОК ---
def scheduled_stock_checker():
    """Периодическая проверка остатков на складе и отправка отчета."""
    notified_products = set()
    while True:
        logging.info(f"[{time.ctime()}] Starting scheduled stock check.")
        products_details = get_all_products_details()
        products_stock = get_stock_from_specific_warehouse()
        
        if products_details and products_stock:
            low_stock_items_data = []
            
            warehouse_key_bl = f'bl_{TARGET_WAREHOUSE_ID}'
            warehouse_key_fulfillment = f'fulfillment_{TARGET_WAREHOUSE_ID}'

            for product_id, details in products_details.items():
                sku = details.get('sku', '')
                if sku in excluded_skus:
                    continue

                stock_info = products_stock.get(str(product_id), {}).get('stock', {})
                total_stock = stock_info.get(warehouse_key_bl, 0) + stock_info.get(warehouse_key_fulfillment, 0)

                if total_stock <= STOCK_THRESHOLD:
                    low_stock_items_data.append((sku, total_stock))

            low_stock_items_data.sort(key=lambda x: x[1], reverse=True)
            
            low_stock_skus = {sku for sku, stock in low_stock_items_data}
            new_low_stock = low_stock_skus - notified_products
            
            if new_low_stock:
                message = f"🔥 *Низкий остаток товара!* 🔥\n\nСледующие товары требуют внимания (Остаток <= {STOCK_THRESHOLD}):\n\n"
                
                for sku, stock in low_stock_items_data:
                    if sku in new_low_stock:
                        message += f"SKU: `{sku}` - **{stock}**\n"
                
                try:
                    bot.send_message(TELEGRAM_CHAT_ID, message, parse_mode='Markdown', message_thread_id=STOCK_TOPIC_ID)
                    notified_products.update(new_low_stock)
                    logging.info(f"Sent notification about {len(new_low_stock)} new low-stock items.")
                except Exception as e:
                    logging.error(f"Failed to send Telegram message in scheduled check: {e}")
            else:
                logging.info("No new low-stock items found.")
        else:
            logging.error("Scheduled check failed to get product data.")
            
        logging.info(f"Stock check finished. Next check in {CHECK_INTERVAL_STOCK} seconds.")
        time.sleep(CHECK_INTERVAL_STOCK)

def scheduled_delivery_checker():
    """Периодическая проверка статусов доставки."""
    while True:
        report = check_delivery_issues(14)
        bot.send_message(TELEGRAM_CHAT_ID, report, parse_mode='Markdown', message_thread_id=DELIVERY_TOPIC_ID)
        logging.info(f"Delivery check finished. Next check in {CHECK_INTERVAL_DELIVERY} seconds.")
        time.sleep(CHECK_INTERVAL_DELIVERY)

# --- ОБРАБОТЧИКИ КОМАНД БОТА ---
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    set_bot_commands(message)
    
    message_text = "Привет! 👋\n\nВыберите одну из опций ниже:"
    
    topic_id_to_send = None
    if message.chat.type in ['group', 'supergroup'] and message.message_thread_id:
        topic_id_to_send = message.message_thread_id

    try:
        bot.send_message(
            message.chat.id,
            message_text,
            reply_markup=create_main_menu_markup(),
            message_thread_id=topic_id_to_send
        )
    except Exception as e:
        logging.error(f"Failed to send welcome message: {e}")

@bot.message_handler(commands=['in_stock'])
def handle_in_stock(message):
    products_details = get_all_products_details()
    products_stock = get_stock_from_specific_warehouse()
    if products_details and products_stock:
        response_message = "*Список товаров в наличии:*\n\n" + get_formatted_products(products_details, products_stock, in_stock_only=True)
    else:
        response_message = "Не удалось получить список товаров."
    send_long_message(message.chat.id, response_message, 'Markdown', reply_markup=create_go_back_markup(), topic_id=STOCK_TOPIC_ID)

@bot.message_handler(commands=['low_stock'])
def handle_low_stock(message):
    products_details = get_all_products_details()
    products_stock = get_stock_from_specific_warehouse()
    if products_details and products_stock:
        response_message = f"*Список товаров с низким остатком (<{STOCK_THRESHOLD}):*\n\n" + get_formatted_products(products_details, products_stock, threshold=STOCK_THRESHOLD)
    else:
        response_message = "Не удалось получить список товаров."
    send_long_message(message.chat.id, response_message, 'Markdown', reply_markup=create_go_back_markup(), topic_id=STOCK_TOPIC_ID)

@bot.message_handler(commands=['excluded'])
def handle_excluded_skus_command(message):
    response_message = get_formatted_excluded_skus()
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_excluded_list_markup(), message_thread_id=STOCK_TOPIC_ID)

@bot.message_handler(commands=['find_sku'])
def handle_find_sku(message):
    try:
        search_query = message.text.split(' ', 1)[1].strip().upper()
        if not search_query:
            raise IndexError
    except IndexError:
        bot.send_message(message.chat.id, "Пожалуйста, укажите часть артикула для поиска. Пример: `/find_sku HD-444`", parse_mode='Markdown', message_thread_id=STOCK_TOPIC_ID)
        return

    loading_message = bot.send_message(message.chat.id, "⏱️ Ищу совпадения...", message_thread_id=STOCK_TOPIC_ID)

    try:
        products_details = get_all_products_details()
        products_stock = get_stock_from_specific_warehouse()
        
        if not products_details or not products_stock:
            bot.edit_message_text("Не удалось получить данные о товарах для поиска.", message.chat.id, loading_message.message_id)
            return

        found_products = []
        warehouse_key_bl = f'bl_{TARGET_WAREHOUSE_ID}'
        warehouse_key_fulfillment = f'fulfillment_{TARGET_WAREHOUSE_ID}'

        for product_id, details in products_details.items():
            sku = details.get('sku', '')
            
            if search_query in sku.upper():
                stock_info = products_stock.get(str(product_id), {}).get('stock', {})
                total_stock = stock_info.get(warehouse_key_bl, 0) + stock_info.get(warehouse_key_fulfillment, 0)
                
                found_products.append({'sku': sku, 'stock': total_stock})
        
        if found_products:
            found_products.sort(key=lambda x: x['stock'], reverse=True)
            
            response_message = f"🔍 *Результаты поиска по `{search_query}`:*\n\n"
            for product in found_products:
                response_message += f"`{product['sku']}` - **{product['stock']}**\n"
            
            send_long_message(message.chat.id, response_message, 'Markdown', reply_markup=create_go_back_markup(), topic_id=STOCK_TOPIC_ID)
        else:
            bot.edit_message_text(f"🔍 Совпадений для артикула `{search_query}` не найдено.", message.chat.id, loading_message.message_id)

    except Exception as e:
        logging.error(f"Error in find_sku handler: {e}")
        bot.edit_message_text("Произошла ошибка при поиске. Попробуйте ещё раз.", message.chat.id, loading_message.message_id)
    finally:
        try:
            bot.delete_message(loading_message.chat.id, loading_message.message_id)
        except Exception as e:
            logging.warning(f"Failed to delete loading message: {e}")

@bot.callback_query_handler(func=lambda call: call.data in ["products_in_stock", "low_stock", "excluded_skus", "main_menu", "delivery_check", "deliveries_last_3_days"])
def handle_callback_query(call):
    bot.answer_callback_query(call.id)
    
    if call.data == "main_menu":
        bot.send_message(
            call.message.chat.id,
            "Привет! 👋\n\nВыберите одну из опций ниже:",
            reply_markup=create_main_menu_markup(),
            message_thread_id=call.message.message_thread_id
        )
        return

    loading_message = bot.send_message(call.message.chat.id, "⏱️ Загружаю...", message_thread_id=call.message.message_thread_id)
    
    try:
        if call.data == "products_in_stock":
            products_details = get_all_products_details()
            products_stock = get_stock_from_specific_warehouse()
            if products_details and products_stock:
                response_message = "*Список товаров в наличии:*\n\n" + get_formatted_products(products_details, products_stock, in_stock_only=True)
            else:
                response_message = "Не удалось получить список товаров."
            send_long_message(call.message.chat.id, response_message, 'Markdown', reply_markup=create_go_back_markup(), topic_id=STOCK_TOPIC_ID)
        
        elif call.data == "low_stock":
            products_details = get_all_products_details()
            products_stock = get_stock_from_specific_warehouse()
            if products_details and products_stock:
                response_message = f"*Список товаров с низким остатком (<{STOCK_THRESHOLD}):*\n\n" + get_formatted_products(products_details, products_stock, threshold=STOCK_THRESHOLD)
            else:
                response_message = "Не удалось получить список товаров."
            send_long_message(call.message.chat.id, response_message, 'Markdown', reply_markup=create_go_back_markup(), topic_id=STOCK_TOPIC_ID)
        
        elif call.data == "excluded_skus":
            response_message = get_formatted_excluded_skus()
            bot.send_message(call.message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_excluded_list_markup(), message_thread_id=STOCK_TOPIC_ID)
        
        elif call.data == "delivery_check":
            report = check_delivery_issues(14)
            bot.send_message(call.message.chat.id, report, parse_mode='Markdown', reply_markup=create_go_back_markup(), message_thread_id=DELIVERY_TOPIC_ID)

        elif call.data == "deliveries_last_3_days":
            report = get_delivery_list(3)
            send_long_message(call.message.chat.id, report, 'Markdown', reply_markup=create_go_back_markup(), topic_id=DELIVERY_TOPIC_ID)
            
    finally:
        try:
            bot.delete_message(loading_message.chat.id, loading_message.message_id)
        except Exception as e:
            logging.warning(f"Failed to delete loading message: {e}")


@bot.message_handler(commands=['exclude_sku'])
def handle_exclude_sku(message):
    try:
        sku_to_exclude = message.text.split(' ', 1)[1].strip()
        excluded_skus.add(sku_to_exclude)
        bot.send_message(message.chat.id, f"SKU `{sku_to_exclude}` добавлено в список исключений.", message_thread_id=STOCK_TOPIC_ID)
    except IndexError:
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU, которое нужно исключить. Пример: `/exclude_sku LS-4745HAK`", message_thread_id=STOCK_TOPIC_ID)

@bot.message_handler(commands=['include_sku'])
def handle_include_sku(message):
    try:
        sku_to_include = message.text.split(' ', 1)[1].strip()
        if sku_to_include in excluded_skus:
            excluded_skus.remove(sku_to_include)
            bot.send_message(message.chat.id, f"SKU `{sku_to_include}` удалено из списка исключений.", message_thread_id=STOCK_TOPIC_ID)
        else:
            bot.send_message(message.chat.id, f"SKU `{sku_to_include}` не было в списке исключений.", message_thread_id=STOCK_TOPIC_ID)
    except IndexError:
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU, которое нужно вернуть в отчеты. Пример: `/include_sku LS-4745HAK`", message_thread_id=STOCK_TOPIC_ID)

@bot.message_handler(commands=['get_id'])
def handle_get_id(message):
    if message.chat.type in ['group', 'supergroup'] and message.reply_to_message:
        topic_id = message.reply_to_message.message_thread_id
        if topic_id:
            bot.reply_to(message, f"ID этого топика: `{topic_id}`")
        else:
            bot.reply_to(message, "Это сообщение не находится в топике.")
    else:
        bot.reply_to(message, "Чтобы узнать ID топика, ответьте этой командой на любое сообщение в топике.")

# --- ФУНКЦИЯ ДЛЯ УСТАНОВКИ КОМАНД ---
def set_bot_commands(message):
    commands = [
        telebot.types.BotCommand("/start", "Показать кнопки с командами"),
        telebot.types.BotCommand("/in_stock", "Показать все товары в наличии"),
        telebot.types.BotCommand("/low_stock", "Показать товары с остатком <10"),
        telebot.types.BotCommand("/excluded", "Показать список исключений"),
        telebot.types.BotCommand("/find_sku", "Найти остаток по SKU"),
        telebot.types.BotCommand("/exclude_sku", "Исключить SKU из отчетов"),
        telebot.types.BotCommand("/include_sku", "Включить SKU обратно в отчеты"),
        telebot.types.BotCommand("/get_id", "Получить ID топика"),
    ]
    try:
        bot.set_my_commands(commands, scope=telebot.types.BotCommandScopeChat(message.chat.id))
    except Exception as e:
        logging.error(f"Failed to set bot commands: {e}")

# --- ТОЧКА ВХОДА В ПРОГРАММУ ---
if __name__ == '__main__':
    logging.info("Bot is starting up.")
    stock_checker_thread = threading.Thread(target=scheduled_stock_checker)
    stock_checker_thread.daemon = True
    stock_checker_thread.start()

    delivery_checker_thread = threading.Thread(target=scheduled_delivery_checker)
    delivery_checker_thread.daemon = True
    delivery_checker_thread.start()

    logging.info("Scheduled checkers are running. Bot polling started.")
    bot.polling(none_stop=True)