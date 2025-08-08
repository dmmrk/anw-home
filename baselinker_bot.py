import requests
import json
import os
import telebot
import threading
import time

# --- НАСТРОЙКИ ---
BASELINKER_API_TOKEN = os.environ.get('BASELINKER_API_TOKEN')
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID')
TELEGRAM_TOPIC_ID = os.environ.get('TELEGRAM_TOPIC_ID')

if not all([BASELINKER_API_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID]):
    print("FATAL ERROR: One or more environment variables are not set.")
    exit()

INVENTORY_ID = "35062" 
STOCK_THRESHOLD = 10 
CHECK_INTERVAL = 3600 # 1 час

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

# --- СПИСОК ИСКЛЮЧЕНИЙ SKU ---
excluded_skus = set()

# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---
def create_main_menu_markup():
    """Creates the main inline keyboard with action buttons."""
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(
        telebot.types.InlineKeyboardButton("Товары в наличии", callback_data="products_in_stock"),
        telebot.types.InlineKeyboardButton("Товары <10", callback_data="low_stock")
    )
    markup.add(telebot.types.InlineKeyboardButton("Список исключений", callback_data="excluded_skus"))
    return markup

def create_go_back_markup():
    """Creates a single 'Главное меню' button."""
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(telebot.types.InlineKeyboardButton("Главное меню", callback_data="main_menu"))
    return markup

def create_excluded_list_markup():
    """Creates a single 'Главное меню' button and exclusion buttons."""
    markup = telebot.types.InlineKeyboardMarkup()
    markup.add(telebot.types.InlineKeyboardButton("Добавить SKU", switch_inline_query_current_chat='/exclude_sku '))
    markup.add(telebot.types.InlineKeyboardButton("Удалить SKU", switch_inline_query_current_chat='/include_sku '))
    return markup

def get_products_from_baselinker():
    """Fetches the full product list from Baselinker."""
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
    """Formats a list of products into a simple string with SKU and total stock."""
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
    message += "`/exclude_sku <название_SKU>`\n"
    message += "`/include_sku <название_SKU>`"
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
        welcome_message = bot.send_message(
            message.chat.id,
            message_text,
            reply_markup=create_main_menu_markup(),
            message_thread_id=TELEGRAM_TOPIC_ID
        )
        bot.pin_chat_message(
            welcome_message.chat.id,
            welcome_message.message_id,
            disable_notification=True
        )
    except Exception as e:
        print(f"Failed to send or pin message: {e}")

@bot.message_handler(commands=['in_stock'])
def handle_in_stock(message):
    products = get_products_from_baselinker()
    if products:
        response_message = "*Список товаров в наличии:*\n\n" + get_formatted_products(products, in_stock_only=True)
    else:
        response_message = "Не удалось получить список товаров."
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_go_back_markup(), message_thread_id=TELEGRAM_TOPIC_ID)

@bot.message_handler(commands=['low_stock'])
def handle_low_stock(message):
    products = get_products_from_baselinker()
    if products:
        response_message = f"*Список товаров с низким остатком (<{STOCK_THRESHOLD}):*\n\n" + get_formatted_products(products, threshold=STOCK_THRESHOLD)
    else:
        response_message = "Не удалось получить список товаров."
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_go_back_markup(), message_thread_id=TELEGRAM_TOPIC_ID)

@bot.message_handler(commands=['excluded'])
def handle_excluded_skus_command(message):
    response_message = get_formatted_excluded_skus()
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', reply_markup=create_excluded_list_markup(), message_thread_id=TELEGRAM_TOPIC_ID)

@bot.callback_query_handler(func=lambda call: call.data in ["products_in_stock", "low_stock", "excluded_skus", "main_menu"])
def handle_callback_query(call):
    if call.data == "main_menu":
        bot.delete_message(call.message.chat.id, call.message.message_id)
        send_welcome(call.message)
        return

    # Отправляем "Загружаю...", чтобы пользователь видел, что команда принята
    loading_message = bot.send_message(call.message.chat.id, "⏱️ Загружаю...", message_thread_id=TELEGRAM_TOPIC_ID)
    
    products = get_products_from_baselinker()
    
    if call.data == "products_in_stock":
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
        bot.send_message(message.chat.id, f"SKU `{sku_to_exclude}` добавлено в список исключений.", message_thread_id=TELEGRAM_TOPIC_ID)
    except IndexError:
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU, которое нужно исключить. Пример: `/exclude_sku LS-4745HA`", message_thread_id=TELEGRAM_TOPIC_ID)

@bot.message_handler(commands=['include_sku'])
def handle_include_sku(message):
    try:
        sku_to_include = message.text.split(' ', 1)[1].strip()
        if sku_to_include in excluded_skus:
            excluded_skus.remove(sku_to_include)
            bot.send_message(message.chat.id, f"SKU `{sku_to_include}` удалено из списка исключений.", message_thread_id=TELEGRAM_TOPIC_ID)
        else:
            bot.send_message(message.chat.id, f"SKU `{sku_to_include}` не было в списке исключений.", message_thread_id=TELEGRAM_TOPIC_ID)
    except IndexError:
        bot.send_message(message.chat.id, "Пожалуйста, укажите SKU, которое нужно вернуть в отчеты. Пример: `/include_sku LS-4745HA`", message_thread_id=TELEGRAM_TOPIC_ID)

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
        telebot.types.BotCommand("/exclude_sku", "Исключить SKU из отчетов"),
        telebot.types.BotCommand("/include_sku", "Включить SKU обратно в отчеты"),
        telebot.types.BotCommand("/get_id", "Получить ID топика"),
    ]
    try:
        bot.set_my_commands(commands, scope=telebot.types.BotCommandScopeChat(message.chat.id))
    except Exception as e:
        print(f"Failed to set bot commands: {e}")

# --- ФУНКЦИЯ ДЛЯ АВТОМАТИЧЕСКИХ ПРОВЕРОК ---
def scheduled_checker():
    notified_products = set()
    while True:
        print(f"[{time.ctime()}] Starting scheduled stock check.")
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
                    notified_products = low_stock_items
                except Exception as e:
                    print(f"Failed to send Telegram message in scheduled check: {e}")
            else:
                print("No new low-stock items found.")
        
        time.sleep(CHECK_INTERVAL)

if __name__ == '__main__':
    checker_thread = threading.Thread(target=scheduled_checker)
    checker_thread.daemon = True
    checker_thread.start()
    
    print("Bot started and is now listening for commands. Scheduled checker is also running.")
    bot.polling(none_stop=True)