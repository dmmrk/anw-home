import requests
import json
import os
import telebot
import threading
import time
from datetime import datetime, timedelta

# --- НАСТРОЙКИ ---
BASELINKER_API_TOKEN = os.environ.get('BASELINKER_API_TOKEN')
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID') # Эта переменная теперь не обязательна для запуска
TELEGRAM_TOPIC_ID = os.environ.get('TELEGRAM_TOPIC_ID')
DELIVERY_TOPIC_ID = os.environ.get('DELIVERY_TOPIC_ID')

# Проверка только критически важных переменных
if not all([BASELINKER_API_TOKEN, TELEGRAM_BOT_TOKEN]):
    print("FATAL ERROR: One or more critical environment variables are not set.")
    exit()

INVENTORY_ID = "35062"
STOCK_THRESHOLD = 10
CHECK_INTERVAL = 3600 # 1 час для проверки остатков
DELIVERY_CHECK_INTERVAL = 3600 # 1 час для проверки доставки
DELIVERY_DELAY_DAYS = 3 # Количество дней без обновления, которое считается задержкой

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
def create_main_menu_markup():
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(
        telebot.types.InlineKeyboardButton("Товары в наличии", callback_data="products_in_stock"),
        telebot.types.InlineKeyboardButton("Товары <10", callback_data="low_stock")
    )
    markup.add(
        telebot.types.InlineKeyboardButton("Проверить доставки", callback_data="check_delivery_callback"),
        telebot.types.InlineKeyboardButton("Доставки за 7 дней", callback_data="last_7_days_deliveries")
    )
    markup.add(
        telebot.types.InlineKeyboardButton("Поиск по SKU", switch_inline_query_current_chat='/check_sku '),
        telebot.types.InlineKeyboardButton("Список исключений", callback_data="excluded_skus")
    )
    return markup

def create_go_back_markup():
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(telebot.types.InlineKeyboardButton("Главное меню", callback_data="main_menu"))
    return markup

def create_excluded_list_markup():
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(telebot.types.InlineKeyboardButton("Добавить SKU", switch_inline_query_current_chat='/exclude_sku '))
    markup.add(telebot.types.InlineKeyboardButton("Удалить SKU", switch_inline_query_current_chat='/include_sku '))
    markup.add(telebot.types.InlineKeyboardButton("Главное меню", callback_data="main_menu"))
    return markup

def get_products_from_baselinker():
    api_url = "https://api.baselinker.com/connector.php"
    headers = {'X-BLToken': BASELINKER_API_TOKEN}
    payload = {
        "method": "getInventoryProductsList",
        "parameters": json.dumps({"inventory_id": INVENTORY_ID})
    }
    
    try:
        response = requests.post(api_url, headers=headers, data=payload)
        response.raise_for_status()
        products_data = response.json()
        
        if products_data.get("status") != "SUCCESS":
            return None
            
        return products_data.get("products", {})
    except requests.exceptions.RequestException as e:
        print(f"Network Error: {e}")
        return None
    except json.JSONDecodeError:
        print("Failed to decode JSON response.")
        return None

def get_formatted_products(products, threshold=None, in_stock_only=False):
    if not products:
        return "Не удалось получить данные о товаров."
    
    message_lines = []

    for product_id, info in products.items():
        try:
            sku = info.get('sku', 'N/A')
            total_stock = sum(int(stock) for stock in info.get('stock', {}).values())

            is_in_stock = total_stock > 0
            is_low_stock = total_stock < STOCK_THRESHOLD
            is_excluded = sku in excluded_skus

            if not is_excluded:
                if in_stock_only and is_in_stock:
                    message_lines.append((sku, total_stock))
                elif threshold is not None and is_low_stock:
                    message_lines.append((sku, total_stock))
                elif threshold is None and not in_stock_only:
                    message_lines.append((sku, total_stock))
        except (ValueError, TypeError):
            continue
    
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
    message = "*Список исключений:*\n\n"
    if not excluded_skus:
        message += "Список исключений пуст."
    else:
        for sku in sorted(list(excluded_skus)):
            message += f"- `{sku}`\n"
    
    message += "\nЧтобы добавить или удалить SKU, нажмите на кнопку ниже или используйте команды:\n"
    return message

# --- ОБРАБОТЧИКИ КОМАНД БОТА ---
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    set_bot_commands(message)
    
    message_text = (
        "Привет! Я бот для проверки остатков в BaseLinker.\n\n"
        "Выберите одну из опций ниже:"
    )
    
    try:
        topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
        bot.send_message(
            message.chat.id,
            message_text,
            reply_markup=create_main_menu_markup(),
            message_thread_id=topic_id
        )
    except Exception as e:
        print(f"Failed to send message: {e}")

@bot.message_handler(commands=['in_stock'])
def handle_in_stock(message):
    products = get_products_from_baselinker()
    if products:
        response_message = "*Список товаров в наличии:*\n\n" + get_formatted_products(products, in_stock_only=True)
    else:
        response_message = "Не удалось получить список товаров."
    topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_go_back_markup(), message_thread_id=topic_id)

@bot.message_handler(commands=['low_stock'])
def handle_low_stock(message):
    products = get_products_from_baselinker()
    if products:
        response_message = f"*Список товаров с низким остатком (<{STOCK_THRESHOLD}):*\n\n" + get_formatted_products(products, threshold=STOCK_THRESHOLD)
    else:
        response_message = "Не удалось получить список товаров."
    topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_go_back_markup(), message_thread_id=topic_id)

@bot.message_handler(commands=['excluded'])
def handle_excluded_skus_command(message):
    response_message = get_formatted_excluded_skus()
    topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_excluded_list_markup(), message_thread_id=topic_id)

@bot.message_handler(commands=['check_delivery'])
def handle_check_delivery(message):
    target_chat_id = message.chat.id
    target_topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else DELIVERY_TOPIC_ID
    
    loading_message = bot.send_message(
        target_chat_id,
        "⏱️ Запускаю проверку статусов доставки...",
        message_thread_id=target_topic_id
    )
    
    notified_orders = set()
    courier_tracking_statuses = get_courier_tracking_statuses_from_baselinker()
    
    check_delivery_issues(notified_orders, courier_tracking_statuses, target_chat_id, target_topic_id, loading_message.message_id, send_full_report=True)

@bot.message_handler(commands=['deliveries_7_days'])
def handle_deliveries_7_days(message):
    target_chat_id = message.chat.id
    target_topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else DELIVERY_TOPIC_ID
    
    loading_message = bot.send_message(
        target_chat_id,
        "⏱️ Загружаю список доставок за последние 7 дней...",
        message_thread_id=target_topic_id
    )

    try:
        courier_tracking_statuses = get_courier_tracking_statuses_from_baselinker()
        deliveries = get_all_deliveries_for_last_n_days(7, courier_tracking_statuses)
        
        if deliveries:
            message_text = "🚚 **Доставки за последние 7 дней:**\n\n"
            for delivery in deliveries:
                message_text += f"Заказ: `{delivery['order_id']}`\n"
                message_text += f"Статус: `{delivery['status_name']}`\n"
                message_text += f"Последнее обновление: `{delivery['last_update']}`\n\n"
        else:
            message_text = "Не удалось получить данные о доставках за последние 7 дней. Возможные причины: нет доставок за этот период или ошибка API."
        
        bot.edit_message_text(
            message_text,
            loading_message.chat.id,
            loading_message.message_id,
            parse_mode='Markdown',
            reply_markup=create_go_back_markup()
        )
    except requests.exceptions.RequestException as e:
        error_message = f"❌ **Ошибка запроса к BaseLinker API:**\n`{e}`"
        bot.edit_message_text(
            error_message,
            loading_message.chat.id,
            loading_message.message_id,
            parse_mode='Markdown'
        )
    
@bot.callback_query_handler(func=lambda call: call.data in ["products_in_stock", "low_stock", "excluded_skus", "main_menu", "check_delivery_callback", "last_7_days_deliveries"])
def handle_callback_query(call):
    if call.data == "main_menu":
        bot.edit_message_text(
            "Привет! Я бот для проверки остатков в BaseLinker.\n\n"
            "Выберите одну из опций ниже:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=create_main_menu_markup()
        )
        return

    loading_message = bot.edit_message_text(
        "⏱️ Загружаю...",
        call.message.chat.id,
        call.message.message_id
    )
    
    if call.data == "products_in_stock":
        products = get_products_from_baselinker()
        if products:
            response_message = "*Список товаров в наличии:*\n\n" + get_formatted_products(products, in_stock_only=True)
        else:
            response_message = "Не удалось получить список товаров."
        bot.edit_message_text(
            response_message,
            loading_message.chat.id,
            loading_message.message_id,
            parse_mode='Markdown',
            reply_markup=create_go_back_markup()
        )
    
    elif call.data == "low_stock":
        products = get_products_from_baselinker()
        if products:
            response_message = f"*Список товаров с низким остатком (<{STOCK_THRESHOLD}):*\n\n" + get_formatted_products(products, threshold=STOCK_THRESHOLD)
        else:
            response_message = "Не удалось получить список товаров."
        bot.edit_message_text(
            response_message,
            loading_message.chat.id,
            loading_message.message_id,
            parse_mode='Markdown',
            reply_markup=create_go_back_markup()
        )
    
    elif call.data == "check_delivery_callback":
        bot.edit_message_text(
            "⏱️ Запускаю проверку статусов доставки...",
            loading_message.chat.id,
            loading_message.message_id,
        )
        notified_orders = set()
        courier_tracking_statuses = get_courier_tracking_statuses_from_baselinker()
        check_delivery_issues(notified_orders, courier_tracking_statuses, call.message.chat.id, call.message.message_thread_id, loading_message.message_id, send_full_report=True)

    elif call.data == "last_7_days_deliveries":
        try:
            courier_tracking_statuses = get_courier_tracking_statuses_from_baselinker()
            deliveries = get_all_deliveries_for_last_n_days(7, courier_tracking_statuses)
            
            if deliveries:
                message_text = "🚚 **Доставки за последние 7 дней:**\n\n"
                for delivery in deliveries:
                    message_text += f"Заказ: `{delivery['order_id']}`\n"
                    message_text += f"Статус: `{delivery['status_name']}`\n"
                    message_text += f"Последнее обновление: `{delivery['last_update']}`\n\n"
            else:
                message_text = "Не удалось получить данные о доставках за последние 7 дней. Возможные причины: нет доставок за этот период или ошибка API."
            
            bot.edit_message_text(
                message_text,
                loading_message.chat.id,
                loading_message.message_id,
                parse_mode='Markdown',
                reply_markup=create_go_back_markup()
            )
        except requests.exceptions.RequestException as e:
            error_message = f"❌ **Ошибка запроса к BaseLinker API:**\n`{e}`"
            bot.edit_message_text(
                error_message,
                loading_message.chat.id,
                loading_message.message_id,
                parse_mode='Markdown'
            )

    elif call.data == "excluded_skus":
        response_message = get_formatted_excluded_skus()
        bot.edit_message_text(
            response_message,
            loading_message.chat.id,
            loading_message.message_id,
            parse_mode='Markdown',
            reply_markup=create_excluded_list_markup()
        )

@bot.message_handler(commands=['exclude_sku'])
def handle_exclude_sku(message):
    try:
        sku_to_exclude = message.text.split(' ', 1)[1].strip()
        excluded_skus.add(sku_to_exclude)
        topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
        bot.send_message(message.chat.id, f"SKU `{sku_to_exclude}` добавлено в список исключений.", message_thread_id=topic_id)
    except IndexError:
        topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU, которое нужно исключить. Пример: `/exclude_sku LS-4745HAK`", message_thread_id=topic_id)

@bot.message_handler(commands=['include_sku'])
def handle_include_sku(message):
    try:
        sku_to_include = message.text.split(' ', 1)[1].strip()
        if sku_to_include in excluded_skus:
            excluded_skus.remove(sku_to_include)
            topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
            bot.send_message(message.chat.id, f"SKU `{sku_to_include}` удалено из списка исключений.", message_thread_id=topic_id)
        else:
            topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
            bot.send_message(message.chat.id, f"SKU `{sku_to_include}` не было в списке исключений.", message_thread_id=topic_id)
    except IndexError:
        topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU, которое нужно вернуть в отчеты. Пример: `/include_sku LS-4745HAK`", message_thread_id=topic_id)

@bot.message_handler(commands=['check_sku'])
def handle_check_sku(message):
    try:
        sku_to_check = message.text.split(' ', 1)[1].strip()
        products = get_products_from_baselinker()
        topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
        if not products:
            bot.send_message(message.chat.id, "Не удалось получить данные о товарах.", message_thread_id=topic_id)
            return

        found_product = None
        for product_id, info in products.items():
            if info.get('sku', '').lower() == sku_to_check.lower():
                found_product = info
                break
        
        if found_product:
            total_stock = sum(int(stock) for stock in found_product.get('stock', {}).values())
            bot.send_message(
                message.chat.id,
                f"Остаток по SKU `{sku_to_check}`: **{total_stock}**",
                parse_mode='Markdown',
                message_thread_id=topic_id
            )
        else:
            bot.send_message(
                message.chat.id,
                f"Товар с SKU `{sku_to_check}` не найден.",
                parse_mode='Markdown',
                message_thread_id=topic_id
            )
    except IndexError:
        topic_id = message.message_thread_id if message.chat.type in ['group', 'supergroup'] else TELEGRAM_TOPIC_ID
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU для поиска. Пример: `/check_sku LS-4745HAK`", message_thread_id=topic_id)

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

def get_courier_tracking_statuses_from_baselinker():
    api_url = "https://api.baselinker.com/connector.php"
    headers = {'X-BLToken': BASELINKER_API_TOKEN}
    payload = {
        "method": "getCourierTrackingStatuses",
        "parameters": json.dumps({"courier_code": "all"})
    }
    
    try:
        response = requests.post(api_url, headers=headers, data=payload)
        response.raise_for_status()
        data = response.json()
        
        if data.get("status") == "SUCCESS":
            return data.get("couriers", {})
        return {}
    except (requests.exceptions.RequestException, json.JSONDecodeError) as e:
        print(f"Failed to get courier tracking statuses: {e}")
        return {}

def get_all_deliveries_for_last_n_days(days, courier_tracking_statuses):
    api_url = "https://api.baselinker.com/connector.php"
    headers = {'X-BLToken': BASELINKER_API_TOKEN}
    payload = {
        "method": "getOrders",
        "parameters": json.dumps({
            "date_from": int(time.time()) - (86400 * days),
            "get_unconfirmed_orders": True,
            "get_packages": True
        })
    }
    
    deliveries_list = []
    
    try:
        response = requests.post(api_url, headers=headers, data=payload)
        response.raise_for_status()
        orders_data = response.json()
        
        if orders_data.get("status") != "SUCCESS":
            print(f"BaseLinker API returned a non-success status: {orders_data}")
            return []
            
        for order in orders_data.get("orders", []):
            order_id = order.get('order_id')
            
            packages = order.get('packages', [])
            for package in packages:
                tracking_status_id = package.get('tracking_status')
                courier_code = package.get('courier_code')
                
                status_name = "Неизвестный статус"
                if courier_code in courier_tracking_statuses and str(tracking_status_id) in courier_tracking_statuses[courier_code]:
                    status_name = courier_tracking_statuses[courier_code][str(tracking_status_id)].get('name', 'Неизвестный статус')
                
                latest_update_timestamp = package.get('last_tracking_update_date', 0)
                latest_update = datetime.fromtimestamp(latest_update_timestamp).strftime('%Y-%m-%d %H:%M:%S')
                
                deliveries_list.append({
                    'order_id': order_id, 
                    'status_name': status_name, 
                    'last_update': latest_update
                })
        
        return deliveries_list
    except requests.exceptions.HTTPError as e:
        print(f"HTTP Error: {e.response.status_code} - {e.response.text}")
        return []
    except requests.exceptions.RequestException as e:
        print(f"Network Error: {e}")
        return []
    except json.JSONDecodeError:
        print("Failed to decode JSON response.")
        print(f"Response text: {response.text}")
        return []

# --- ФУНКЦИИ ДЛЯ АВТОМАТИЧЕСКИХ ПРОВЕРОК ---
def scheduled_stock_checker():
    notified_products = set()
    while True:
        print(f"[{time.ctime()}] Starting scheduled stock check.")
        if TELEGRAM_CHAT_ID:
            products = get_products_from_baselinker()
            if products:
                low_stock_items = {
                    product_id for product_id, info in products.items() 
                    if info.get('sku') not in excluded_skus and sum(int(stock) for stock in info.get('stock', {}).values()) <= STOCK_THRESHOLD
                }

                new_low_stock = low_stock_items - notified_products
                
                if new_low_stock:
                    message = f"🔥 *Низкий остаток товара!* 🔥\n\nСледующие товары требуют внимания (Остаток <= {STOCK_THRESHOLD}):\n\n"
                    
                    for product_id in new_low_stock:
                        info = products.get(product_id)
                        total_stock = sum(int(stock) for stock in info.get('stock', {}).values())
                        message += f"SKU: `{info.get('sku', 'N/A')}` - **{total_stock}**\n"
                    
                    try:
                        bot.send_message(TELEGRAM_CHAT_ID, message, parse_mode='Markdown', reply_markup=create_go_back_markup(), message_thread_id=TELEGRAM_TOPIC_ID)
                        notified_products.update(new_low_stock)
                    except Exception as e:
                        print(f"Failed to send Telegram message in scheduled check: {e}")
                else:
                    print("No new low-stock items found.")
        else:
            print("TELEGRAM_CHAT_ID is not set. Scheduled stock check skipped.")
        
        time.sleep(CHECK_INTERVAL)

def check_delivery_issues(notified_orders, courier_tracking_statuses, chat_id, topic_id, message_id=None, send_full_report=False):
    api_url = "https://api.baselinker.com/connector.php"
    headers = {'X-BLToken': BASELINKER_API_TOKEN}
    payload = {
        "method": "getOrders",
        "parameters": json.dumps({
            "date_from": int(time.time()) - (86400 * 14),
            "get_unconfirmed_orders": True,
            "get_packages": True
        })
    }
    
    try:
        response = requests.post(api_url, headers=headers, data=payload)
        response.raise_for_status()
        orders_data = response.json()
        
        if orders_data.get("status") != "SUCCESS":
            return
            
        problem_orders = []
        now = datetime.now()
        delay_threshold = timedelta(days=DELIVERY_DELAY_DAYS)

        for order in orders_data.get("orders", []):
            order_id = order.get('order_id')
            
            packages = order.get('packages', [])
            for package in packages:
                tracking_status_id = package.get('tracking_status')
                courier_code = package.get('courier_code')
                
                status_name = "Неизвестный статус"
                if courier_code in courier_tracking_statuses and str(tracking_status_id) in courier_tracking_statuses[courier_code]:
                    status_name = courier_tracking_statuses[courier_code][str(tracking_status_id)].get('name', 'Неизвестный статус')
                
                is_problem = "error" in status_name.lower() or "return" in status_name.lower() or "неудач" in status_name.lower()
                is_delivered = "delivered" in status_name.lower() or "dostarczono" in status_name.lower() or "доставлен" in status_name.lower()
                
                latest_update_timestamp = package.get('last_tracking_update_date', 0)
                
                is_delayed = False
                if latest_update_timestamp:
                    latest_update = datetime.fromtimestamp(latest_update_timestamp)
                    is_delayed = (now - latest_update) > delay_threshold

                if (is_problem or is_delayed) and not is_delivered and order_id not in notified_orders:
                    problem_orders.append({
                        'order_id': order_id, 
                        'status_name': status_name, 
                        'is_delayed': is_delayed,
                        'is_problem_status': is_problem
                    })
                    notified_orders.add(order_id)
        
        if problem_orders:
            message = "⚠️ **Обнаружены проблемы с доставкой!** ⚠️\n\n"
            for p in problem_orders:
                message += f"Заказ: `{p['order_id']}`\n"
                message += f"Статус: `{p['status_name']}`\n"
                if p['is_delayed']:
                    message += f"❗ **Задержка** (нет обновлений > {DELIVERY_DELAY_DAYS} дн.)\n"
                message += "\n"
            
            if message_id is None:
                bot.send_message(
                    chat_id,
                    message,
                    parse_mode='Markdown',
                    reply_markup=create_go_back_markup(),
                    message_thread_id=topic_id
                )
            else:
                bot.edit_message_text(
                    message,
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=create_go_back_markup(),
                )
        elif send_full_report:
            if message_id is None:
                 bot.send_message(
                    chat_id,
                    "✅ **Проблем с доставкой не найдено.**",
                    parse_mode='Markdown',
                    reply_markup=create_go_back_markup(),
                    message_thread_id=topic_id
                )
            else:
                bot.edit_message_text(
                    "✅ **Проблем с доставкой не найдено.**",
                    chat_id,
                    message_id,
                    parse_mode='Markdown',
                    reply_markup=create_go_back_markup(),
                )
    except requests.exceptions.RequestException as e:
        print(f"Network Error during delivery check: {e}")
    except json.JSONDecodeError:
        print("Failed to decode JSON response for orders.")
    except Exception as e:
        print(f"An unexpected error occurred during delivery check: {e}")


def scheduled_delivery_checker():
    notified_orders = set()
    while True:
        print(f"[{time.ctime()}] Starting scheduled delivery check.")
        if TELEGRAM_CHAT_ID and DELIVERY_TOPIC_ID:
            courier_tracking_statuses = get_courier_tracking_statuses_from_baselinker()
            check_delivery_issues(notified_orders, courier_tracking_statuses, TELEGRAM_CHAT_ID, DELIVERY_TOPIC_ID)
        else:
            print("TELEGRAM_CHAT_ID or DELIVERY_TOPIC_ID is not set. Scheduled delivery check skipped.")
        time.sleep(DELIVERY_CHECK_INTERVAL)

def set_bot_commands(message):
    commands = [
        telebot.types.BotCommand("/start", "Показать кнопки с командами"),
        telebot.types.BotCommand("/in_stock", "Показать все товары в наличии"),
        telebot.types.BotCommand("/low_stock", "Показать товары с остатком <10"),
        telebot.types.BotCommand("/check_delivery", "Проверить задержки и ошибки доставки"),
        telebot.types.BotCommand("/deliveries_7_days", "Показать все доставки за 7 дней"),
        telebot.types.BotCommand("/check_sku", "Проверить остаток товара по SKU"),
        telebot.types.BotCommand("/excluded", "Показать список исключений"),
        telebot.types.BotCommand("/exclude_sku", "Исключить SKU из отчетов"),
        telebot.types.BotCommand("/include_sku", "Включить SKU обратно в отчеты"),
        telebot.types.BotCommand("/get_id", "Получить ID топика"),
    ]
    try:
        bot.set_my_commands(commands, scope=telebot.types.BotCommandScopeChat(message.chat.id))
    except Exception as e:
        print(f"Failed to set bot commands: {e}")


if __name__ == '__main__':
    stock_checker_thread = threading.Thread(target=scheduled_stock_checker)
    stock_checker_thread.daemon = True
    stock_checker_thread.start()
    
    delivery_checker_thread = threading.Thread(target=scheduled_delivery_checker)
    delivery_checker_thread.daemon = True
    delivery_checker_thread.start()
    
    print("Bot started and is now listening for commands. Scheduled checkers are also running.")
    bot.polling(none_stop=True)