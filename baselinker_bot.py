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

# --- ФУНКЦИИ ДЛЯ РАБОТЫ С BASELINKER ---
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

def get_formatted_products(products, threshold=None):
    """Formats a list of products into a simple string with SKU and total stock."""
    if not products:
        return "Не удалось получить данные о товаров."
    
    message_lines = []

    for product_id, info in products.items():
        try:
            sku = info.get('sku', 'N/A')
            total_stock = sum(int(stock) for stock in info.get('stock', {}).values())

            if sku not in excluded_skus and (threshold is None or total_stock <= threshold):
                message_lines.append((sku, total_stock))
        except (ValueError, TypeError):
            continue
    
    message_lines.sort(key=lambda x: x[1], reverse=True)
    
    formatted_message = ""
    if not message_lines:
        return "🎉 Все товары в наличии!"

    for sku, stock in message_lines:
        formatted_message += f"{sku} - {stock}\n"
    
    return formatted_message.strip()

# --- ОБРАБОТЧИКИ КОМАНД БОТА ---
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    keyboard = telebot.types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    button_all = telebot.types.KeyboardButton('Общий список товаров')
    button_low_stock = telebot.types.KeyboardButton('Товары < 10')
    keyboard.add(button_all, button_low_stock)
    
    bot.reply_to(message, "Привет! Я бот для проверки остатков в BaseLinker.\n"
                          "Выберите команду ниже:", reply_markup=keyboard)

@bot.message_handler(func=lambda message: message.text == 'Общий список товаров')
@bot.message_handler(commands=['all_products'])
def handle_all_products(message):
    bot.send_message(message.chat.id, "⏱ Загружаю полный список товаров, пожалуйста, подождите...", message_thread_id=TELEGRAM_TOPIC_ID)
    products = get_products_from_baselinker()
    if products:
        response_message = get_formatted_products(products)
        
        message_parts = []
        current_message_part = ""
        for line in response_message.split('\n'):
            if len(current_message_part) + len(line) + 1 < 4096:
                current_message_part += line + '\n'
            else:
                message_parts.append(current_message_part)
                current_message_part = line + '\n'
        message_parts.append(current_message_part)

        for part in message_parts:
            if part.strip():
                bot.send_message(message.chat.id, part, parse_mode='Markdown', message_thread_id=TELEGRAM_TOPIC_ID)
    else:
        bot.send_message(message.chat.id, "Не удалось получить список товаров.", parse_mode='Markdown', message_thread_id=TELEGRAM_TOPIC_ID)

@bot.message_handler(func=lambda message: message.text == 'Товары < 10')
@bot.message_handler(commands=['low_stock'])
def handle_low_stock(message):
    bot.send_message(message.chat.id, "⏱ Загружаю список товаров с низким остатком...", message_thread_id=TELEGRAM_TOPIC_ID)
    products = get_products_from_baselinker()
    if products:
        response_message = get_formatted_products(products, threshold=STOCK_THRESHOLD)
    else:
        response_message = "Не удалось получить список товаров."
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown', message_thread_id=TELEGRAM_TOPIC_ID)

@bot.message_handler(commands=['exclude_sku'])
def handle_exclude_sku(message):
    try:
        sku_to_exclude = message.text.split(' ', 1)[1].strip()
        excluded_skus.add(sku_to_exclude)
        bot.send_message(message.chat.id, f"SKU `{sku_to_exclude}` добавлено в список исключений. Оно больше не будет отображаться в отчетах.", message_thread_id=TELEGRAM_TOPIC_ID)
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

# --- ФУНКЦИЯ ДЛЯ АВТОМАТИЧЕСКИХ ПРОВЕРОК ---
def scheduled_checker():
    """A separate thread for periodic stock checks and notifications."""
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
                    bot.send_message(TELEGRAM_CHAT_ID, message, parse_mode='Markdown', message_thread_id=TELEGRAM_TOPIC_ID)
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