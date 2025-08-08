import requests
import json
import os
import telebot
import threading
import time

# --- НАСТРОЙКИ ---
# Эти данные будут загружены из Heroku Config Vars
BASELINKER_API_TOKEN = os.environ.get('BASELINKER_API_TOKEN')
TELEGRAM_BOT_TOKEN = os.environ.get('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.environ.get('TELEGRAM_CHAT_ID')

if not all([BASELINKER_API_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID]):
    print("FATAL ERROR: One or more environment variables are not set.")
    exit()

INVENTORY_ID = "bl_1"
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
    """Formats a list of products into a readable string."""
    if not products:
        return "Не удалось получить данные о товарах."
    
    message = ""
    items_to_report = []

    for product_id, info in products.items():
        try:
            stock_quantity = int(info.get('quantity', 0))
            if threshold is None or stock_quantity <= threshold:
                items_to_report.append({
                    'name': info.get('name', 'N/A'),
                    'stock': stock_quantity,
                    'sku': info.get('sku', 'N/A')
                })
        except (ValueError, TypeError):
            continue
            
    if not items_to_report:
        return "🎉 Все товары в наличии!"

    for product in items_to_report:
        message += (
            f"▪️ *{product['name']}*\n"
            f"   SKU: `{product['sku']}`\n"
            f"   Остаток: **{product['stock']}**\n\n"
        )
    return message

# --- ОБРАБОТЧИКИ КОМАНД БОТА ---
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "Привет! Я бот для проверки остатков в BaseLinker.\n"
                          "Доступные команды:\n"
                          " /all_products - Показать полный список товаров\n"
                          " /low_stock - Показать товары, которых осталось мало (< 5)")

@bot.message_handler(commands=['all_products'])
def handle_all_products(message):
    bot.send_message(message.chat.id, "⏱ Загружаю полный список товаров, пожалуйста, подождите...")
    products = get_products_from_baselinker()
    if products:
        response_message = get_formatted_products(products)
    else:
        response_message = "Не удалось получить список товаров."
    bot.send_message(message.chat.id, response_message, parse_mode='Markdown')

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
                if int(info.get('quantity', 0)) <= STOCK_THRESHOLD
            }

            new_low_stock = low_stock_items - notified_products
            
            if new_low_stock:
                message = f"🔥 *Низкий остаток товара!* 🔥\n\nСледующие товары требуют внимания (Остаток <= {STOCK_THRESHOLD}):\n\n"
                
                for product_id in new_low_stock:
                    info = products.get(product_id)
                    message += (
                        f"▪️ *{info.get('name', 'N/A')}*\n"
                        f"   SKU: `{info.get('sku', 'N/A')}`\n"
                        f"   Остаток: **{info.get('quantity', 0)}**\n\n"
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
    # Запускаем автоматическую проверку в отдельном потоке
    checker_thread = threading.Thread(target=scheduled_checker)
    checker_thread.daemon = True
    checker_thread.start()
    
    print("Bot started and is now listening for commands. Scheduled checker is also running.")
    # Запускаем бота, который слушает команды
    bot.polling(none_stop=True)