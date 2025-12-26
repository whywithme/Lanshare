import sys
import subprocess
import os
import json
import threading
import socket

# --- 1. БЕЗОПАСНАЯ ПРОВЕРКА ЗАВИСИМОСТЕЙ ---
try:
    from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                                 QHBoxLayout, QLabel, QLineEdit, QPushButton, 
                                 QProgressBar, QTabWidget, QFileDialog, QMessageBox, 
                                 QListWidget, QSystemTrayIcon, QMenu, QStyle) # <--- Добавлен QStyle
    from PyQt6.QtCore import Qt, QThread, pyqtSignal, QObject
    from PyQt6.QtGui import QAction
except ImportError:
    print("Библиотека PyQt6 не найдена. Начинаю установку...")
    try:
        subprocess.check_call([sys.executable, '-m', 'pip', 'install', 'PyQt6'])
        print("Установка завершена successfully!")
        print("Пожалуйста, перезапустите программу вручную.")
        input("Нажмите Enter для выхода...")
        sys.exit()
    except Exception as e:
        print(f"Не удалось установить библиотеки автоматически: {e}")
        print("Попробуйте ввести в терминале: pip install PyQt6")
        input("Нажмите Enter для выхода...")
        sys.exit()

# --- ОСНОВНОЙ КОД ---

# --- КОНФИГУРАЦИЯ ---
APP_VERSION = 1.0
PORT_FILE = 5005
PORT_UPDATE = 5006
PORT_DISCOVERY = 5007
BUFFER_SIZE = 4096
HEADER_SIZE = 1024

STYLESHEET = """
QMainWindow { background-color: #1e1e2e; }
QLabel { color: #cdd6f4; font-size: 14px; }
QLineEdit { background-color: #313244; color: #cdd6f4; border: 1px solid #45475a; border-radius: 5px; padding: 5px; }
QPushButton { background-color: #89b4fa; color: #1e1e2e; border-radius: 5px; padding: 8px; font-weight: bold; }
QPushButton:hover { background-color: #b4befe; }
QProgressBar { border: 1px solid #45475a; border-radius: 5px; background-color: #313244; text-align: center; color: white; }
QProgressBar::chunk { background-color: #a6e3a1; }
QTabWidget::pane { border: 1px solid #45475a; }
QTabBar::tab { background: #313244; color: #cdd6f4; padding: 8px 12px; }
QTabBar::tab:selected { background: #89b4fa; color: #1e1e2e; }
"""

class UpdateManager(QObject):
    def __init__(self):
        super().__init__()
        self.running = True
        threading.Thread(target=self.run_update_server, daemon=True).start()
        threading.Thread(target=self.run_discovery_listener, daemon=True).start()
        self.broadcast_check()

    def run_update_server(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("0.0.0.0", PORT_UPDATE))
            s.listen(5)
            while self.running:
                try:
                    conn, _ = s.accept()
                    with open(__file__, "rb") as f:
                        conn.sendall(f.read())
                    conn.close()
                except: pass
        except: pass

    def broadcast_check(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        msg = json.dumps({"type": "CHECK_VER", "ver": APP_VERSION}).encode()
        try:
            sock.sendto(msg, ('<broadcast>', PORT_DISCOVERY))
        except: pass
        sock.close()

    def run_discovery_listener(self):
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            udp.bind(("0.0.0.0", PORT_DISCOVERY))
        except: return
        
        while self.running:
            try:
                data, addr = udp.recvfrom(1024)
                msg = json.loads(data.decode())
                if msg['type'] == 'CHECK_VER':
                    if APP_VERSION > msg['ver']:
                        resp = json.dumps({"type": "I_HAVE_NEWER", "ver": APP_VERSION})
                        udp.sendto(resp.encode(), addr)
                elif msg['type'] == 'I_HAVE_NEWER':
                    if msg['ver'] > APP_VERSION:
                        self.perform_update(addr[0])
            except Exception as e: pass

    def perform_update(self, ip):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.connect((ip, PORT_UPDATE))
            new_code = b""
            while True:
                chunk = s.recv(4096)
                if not chunk: break
                new_code += chunk
            s.close()
            with open("update_tmp.py", "wb") as f:
                f.write(new_code)
            bat_script = f"""
            @echo off
            timeout /t 1 >nul
            move /y "update_tmp.py" "{os.path.basename(__file__)}"
            start "" "{sys.executable}" "{os.path.basename(__file__)}"
            del "%~f0"
            """
            with open("updater.bat", "w") as f:
                f.write(bat_script)
            subprocess.Popen("updater.bat", shell=True)
            os._exit(0)
        except Exception as e:
            print(f"Ошибка обновления: {e}")

class FileWorker(QObject):
    request_signal = pyqtSignal(object, str, str, int)
    progress_signal = pyqtSignal(int)
    log_signal = pyqtSignal(str)

    def __init__(self, banned_ips):
        super().__init__()
        self.running = True
        self.banned_ips = banned_ips
        self.socket = None

    def start_server(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.socket.bind(("0.0.0.0", PORT_FILE))
            self.socket.listen(5)
            self.log_signal.emit(f"Служба запущена на порту {PORT_FILE}")
            while self.running:
                try:
                    conn, addr = self.socket.accept()
                    if addr[0] in self.banned_ips:
                        conn.close()
                        continue
                    header = conn.recv(HEADER_SIZE).decode().strip()
                    try:
                        meta = json.loads(header)
                        self.request_signal.emit(conn, addr[0], meta['filename'], meta['size'])
                    except: conn.close()
                except: break
        except Exception as e:
            self.log_signal.emit(f"Ошибка сервера: {e}")

class MainApp(QMainWindow):
    # --- ИСПРАВЛЕНИЕ: Добавлен сигнал логирования для класса окна ---
    log_signal = pyqtSignal(str) 

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Lanshare v{APP_VERSION}") # --- ИСПРАВЛЕНИЕ: Новое имя
        self.setGeometry(100, 100, 600, 500)
        self.setStyleSheet(STYLESHEET)
        
        self.banned_ips = set()
        self.tray_icon = None
        
        # Подключаем свой сигнал к функции лога
        self.log_signal.connect(self.log)

        self.init_ui()
        self.init_tray()
        self.start_backend()

    def init_ui(self):
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        
        # Send Tab
        tab_send = QWidget()
        l_send = QVBoxLayout()
        self.inp_ip = QLineEdit(); self.inp_ip.setPlaceholderText("IP получателя")
        self.btn_file = QPushButton("Выбрать файл")
        self.lbl_file = QLabel("Файл не выбран")
        self.btn_send = QPushButton("Отправить"); self.btn_send.setEnabled(False)
        self.prog_send = QProgressBar()
        
        self.btn_file.clicked.connect(self.select_file)
        self.btn_send.clicked.connect(self.send_file_thread)
        
        l_send.addWidget(QLabel("Отправка файла"))
        l_send.addWidget(self.inp_ip)
        l_send.addWidget(self.btn_file)
        l_send.addWidget(self.lbl_file)
        l_send.addWidget(self.btn_send)
        l_send.addWidget(self.prog_send)
        l_send.addStretch()
        tab_send.setLayout(l_send)
        
        # Recv Tab
        tab_recv = QWidget()
        l_recv = QVBoxLayout()
        self.lbl_my_ip = QLabel(f"Ваш IP: {self.get_local_ip()}")
        self.list_log = QListWidget()
        self.prog_recv = QProgressBar()
        
        l_recv.addWidget(self.lbl_my_ip)
        l_recv.addWidget(self.list_log)
        l_recv.addWidget(self.prog_recv)
        tab_recv.setLayout(l_recv)
        
        # Ban Tab
        tab_ban = QWidget()
        l_ban = QVBoxLayout()
        self.inp_ban = QLineEdit(); self.inp_ban.setPlaceholderText("IP для бана")
        self.btn_ban = QPushButton("Забанить")
        self.list_ban = QListWidget()
        self.btn_ban.clicked.connect(self.add_ban)
        
        l_ban.addWidget(QLabel("Черный список"))
        l_ban.addWidget(self.inp_ban)
        l_ban.addWidget(self.btn_ban)
        l_ban.addWidget(self.list_ban)
        tab_ban.setLayout(l_ban)

        self.tabs.addTab(tab_send, "Отправить")
        self.tabs.addTab(tab_recv, "Получить")
        self.tabs.addTab(tab_ban, "Безопасность")
        
        self.file_path = None

    def init_tray(self):
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = QSystemTrayIcon(self)
            # --- ИСПРАВЛЕНИЕ: Правильный способ вызова стандартной иконки в PyQt6 ---
            icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            self.tray_icon.setIcon(icon)
            
            menu = QMenu()
            action_show = QAction("Развернуть", self)
            action_show.triggered.connect(self.show)
            action_quit = QAction("Выход", self)
            action_quit.triggered.connect(QApplication.instance().quit)
            
            menu.addAction(action_show)
            menu.addAction(action_quit)
            self.tray_icon.setContextMenu(menu)
            self.tray_icon.show()
            self.tray_icon.activated.connect(lambda r: self.show() if r == QSystemTrayIcon.ActivationReason.DoubleClick else None)

    def closeEvent(self, event):
        if self.tray_icon and self.tray_icon.isVisible():
            event.ignore()
            self.hide()
            self.tray_icon.showMessage("Lanshare", "Свернуто в трей", QSystemTrayIcon.MessageIcon.Information, 2000)
        else:
            event.accept()

    def start_backend(self):
        self.updater = UpdateManager()
        self.thread = QThread()
        self.worker = FileWorker(self.banned_ips)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.start_server)
        self.worker.log_signal.connect(self.log)
        self.worker.request_signal.connect(self.handle_request)
        self.thread.start()

    def handle_request(self, conn, ip, filename, size):
        if self.isHidden() and self.tray_icon:
            self.tray_icon.showMessage("Входящий файл!", f"{ip}: {filename}", QSystemTrayIcon.MessageIcon.Warning, 5000)
        
        size_str = f"{size / 1024 / 1024:.2f} MB" if size > 1024*1024 else f"{size / 1024:.2f} KB"
        msg = QMessageBox(self)
        msg.setWindowTitle("Входящий файл")
        msg.setText(f"Принять файл от {ip}?\n\nФайл: {filename}\nРазмер: {size_str}")
        msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        
        if msg.exec() == QMessageBox.StandardButton.Yes:
            conn.send(b'1')
            self.receive_data(conn, filename, size)
        else:
            conn.send(b'0')
            conn.close()
            self.log(f"Отклонен файл от {ip}")

    def receive_data(self, conn, filename, size):
        try:
            received = 0
            safe_name = os.path.basename(filename)
            with open(f"downloaded_{safe_name}", "wb") as f:
                while True:
                    chunk = conn.recv(BUFFER_SIZE)
                    if not chunk: break
                    f.write(chunk)
                    received += len(chunk)
                    self.prog_recv.setValue(int(received/size*100) if size > 0 else 0)
                    QApplication.processEvents()
            self.log(f"Файл получен: {safe_name}")
            if self.isHidden() and self.tray_icon:
                self.tray_icon.showMessage("Успех", f"Файл {safe_name} скачан!", QSystemTrayIcon.MessageIcon.Information)
        except Exception as e:
            self.log(f"Ошибка загрузки: {e}")
        finally:
            conn.close()

    def send_file_thread(self):
        ip = self.inp_ip.text()
        if not ip or not self.file_path: return
        threading.Thread(target=self.send_logic, args=(ip, self.file_path)).start()

    def send_logic(self, ip, path):
        try:
            size = os.path.getsize(path)
            name = os.path.basename(path)
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(10)
            s.connect((ip, PORT_FILE))
            
            meta_dict = {"filename": name, "size": size}
            meta_json = json.dumps(meta_dict).encode('utf-8')
            header = meta_json + b' ' * (HEADER_SIZE - len(meta_json))
            
            s.send(header)
            resp = s.recv(1)
            
            if resp == b'1':
                sent = 0
                with open(path, "rb") as f:
                    while True:
                        chunk = f.read(BUFFER_SIZE)
                        if not chunk: break
                        s.sendall(chunk)
                        sent += len(chunk)
                        # Можно добавить обновление прогрессбара через сигнал
                self.log_signal.emit(f"Файл успешно отправлен на {ip}")
            else:
                self.log_signal.emit("Получатель отклонил файл")
            s.close()
        except Exception as e:
            self.log_signal.emit(f"Ошибка отправки: {e}")

    def select_file(self):
        path, _ = QFileDialog.getOpenFileName(self)
        if path:
            self.file_path = path
            self.lbl_file.setText(os.path.basename(path))
            self.btn_send.setEnabled(True)

    def get_local_ip(self):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(('10.255.255.255', 1))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except: return "127.0.0.1"

    def add_ban(self):
        ip = self.inp_ban.text()
        if ip:
            self.banned_ips.add(ip)
            self.list_ban.addItem(ip)
            self.inp_ban.clear()
            self.worker.banned_ips = self.banned_ips

    def log(self, text):
        self.list_log.addItem(text)
        self.list_log.scrollToBottom()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    window = MainApp()
    window.show()
    sys.exit(app.exec())