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

if not all([BASELINKER_API_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID]):
    print("FATAL ERROR: One or more environment variables are not set.")
    exit()

INVENTORY_ID = "35062" # Обновлённый ID склада
STOCK_THRESHOLD = 5
CHECK_INTERVAL = 3600 # 1 час

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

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
    """Formats a list of products into a readable string with only SKU and stock."""
    if not products:
        return "Не удалось получить данные о товарах."
    
    message = ""
    items_to_report = []

    for product_id, info in products.items():
        try:
            total_stock = sum(int(stock) for stock in info.get('stock', {}).values())
            
            if threshold is None or total_stock <= threshold:
                
                stock_details = ""
                for warehouse_id, stock_quantity in info.get('stock', {}).items():
                    stock_details += f"      - `{warehouse_id}`: **{stock_quantity}**\n"
                
                items_to_report.append({
                    'sku': info.get('sku', 'N/A'),
                    'total_stock': total_stock,
                    'stock_details': stock_details
                })
        except (ValueError, TypeError):
            continue
            
    if not items_to_report:
        return "🎉 Все товары в наличии!"

    for product in items_to_report:
        message += (
            f"▪️ SKU: `{product['sku']}`\n"
            f"   Общий остаток: **{product['total_stock']}**\n"
            f"   Детали по складам:\n"
            f"{product['stock_details']}\n"
        )
    return message

# --- ОБРАБОТЧИКИ КОМАНД БОТА ---
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    keyboard = telebot.types.ReplyKeyboardMarkup(row_width=2, resize_keyboard=True)
    button_all = telebot.types.KeyboardButton('Общий список товаров')
    button_low_stock = telebot.types.KeyboardButton('Товары < 5')
    keyboard.add(button_all, button_low_stock)
    
    bot.reply_to(message, "Привет! Я бот для проверки остатков в BaseLinker.\n"
                          "Выберите команду ниже:", reply_markup=keyboard)

@bot.message_handler(func=lambda message: message.text == 'Общий список товаров')
@bot.message_handler(commands=['all_products'])
def handle_all_products(message):
    bot.send_message(message.chat.id, "⏱ Загружаю полный список товаров, пожалуйста, подождите...")
    products = get_products_from_baselinker()
    if products:
        response_message = get_formatted_products(products)
    else:
        response_message = "Не удалось получить список товаров."
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown')

@bot.message_handler(func=lambda message: message.text == 'Товары < 5')
@bot.message_handler(commands=['low_stock'])
def handle_low_stock(message):
    bot.send_message(message.chat.id, "⏱ Загружаю список товаров с низким остатком...")
    products = get_products_from_baselinker()
    if products:
        response_message = get_formatted_products(products, threshold=STOCK_THRESHOLD)
    else:
        response_message = "Не удалось получить список товаров."
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown')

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
                if sum(int(stock) for stock in info.get('stock', {}).values()) <= STOCK_THRESHOLD
            }

            new_low_stock = low_stock_items - notified_products
            
            if new_low_stock:
                message = f"🔥 *Низкий остаток товара!* 🔥\n\nСледующие товары требуют внимания (Остаток <= {STOCK_THRESHOLD}):\n\n"
                
                for product_id in new_low_stock:
                    info = products.get(product_id)
                    total_stock = sum(int(stock) for stock in info.get('stock', {}).values())
                    message += (
                        f"▪️ SKU: `{info.get('sku', 'N/A')}`\n"
                        f"   Общий остаток: **{total_stock}**\n\n"
                    )
                
                try:
                    bot.send_message(TELEGRAM_CHAT_ID, message, parse_mode='Markdown')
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