import winreg
import os
import re
import time
from pathlib import Path


class SteamMonitor(object):
    """
    Мониторинг загрузок Steam
    """

    _Downloads = {'Running Update', 'Downloading', 'Preallocating', 'Reconfiguring', 'Staging'}
    _Fully_Installed = 'Fully Installed'
    _Speed_Pattern = re.compile(r'Current download rate: (\d+\.?\d*)')
    _Update_Change_Pattern = re.compile(r'AppID (\d+).*update changed :(.*)')
    _State_Change_Pattern = re.compile(r'AppID (\d+).*state changed :(.*)')

    def __init__(self):
        self.base_path: str = self._get_steam_install_path()
        self.downloading_path: str = self._get_downloading_path()
        self.log_file: str = self._get_log_file_path()
        self.apps_names: dict[str, str] = self._get_apps_names()
        pass


    def _get_steam_install_path(self) -> str:
        """
        Находит путь установки Steam через реестр Windows
        """

        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, str(Path("Software", "Valve", "Steam")))
            steam_path, _ = winreg.QueryValueEx(key, 'SteamPath')
            winreg.CloseKey(key)
            return steam_path
        except Exception as e:
            print(f"Ошибка: Не удалось найти путь установки Steam в реестре.")
            raise e
        

    def _get_downloading_path(self) -> str:
        """
        Возвращает путь к папке с загрузками
        """

        dd = Path(self.base_path, "steamapps", "downloading")
        if not os.path.exists(dd):
            print("Нет папки с загрузками")
            raise FileNotFoundError(dd)
        return str(dd)
    

    def _get_log_file_path(self) -> str:
        """
        Возвращает путь к файлу с логами
        """

        log_file = Path(self.base_path, 'logs', 'content_log.txt')
        if not log_file.exists():
            raise FileNotFoundError(log_file)
        return str(log_file)


    def _get_apps_names(self) -> dict[str, str]:
        """
        Возвращает словарь, хранящий айди приложения и его название
        """

        acf_dir = Path(self.base_path, "steamapps")
        if not acf_dir.exists():
            raise FileNotFoundError

        apps = {}

        name_pattern = re.compile(r'"name"\s+"([^"]+)"')
        for acf_file in acf_dir.glob("appmanifest_*.acf"):
            try:
                content = acf_file.read_text(encoding='utf-8', errors='ignore')
                match = name_pattern.search(content)
                if match:
                    app_id = acf_file.stem.split('_')[-1]
                    apps[app_id] = match.group(1)
            except Exception as e:
                print(f"Ошибка чтения {acf_file.name}")
                raise e
            
        return apps
    

    def _update_apps_names(self) -> None:
        """
        Когда встречается айди, которого нет в словаре,
        заново считываются файлы приложений
        """

        self.apps_names = self._get_apps_names()
    

    def _get_last_log_lines_reversed(self, log_file, num_lines=100) -> list[str]:
        """Считывает последние N строк из файла, чтобы не грузить память"""

        block_size = 4096
        buffer = ""
        with open(log_file, 'rb') as f:
            f.seek(0, os.SEEK_END)
            file_size = f.tell()
            
            while file_size > 0:
                read_size = min(block_size, file_size)
                file_size -= read_size
                f.seek(file_size)
                chunk = f.read(read_size)
                
                buffer = chunk.decode('utf-8', errors='ignore') + buffer

                lines = buffer.splitlines()
                
                if len(lines) > num_lines:
                    return list(reversed(lines[-num_lines:]))

            return list(reversed(lines))


    def _parse_steam_logs(self, logs: list[str]):
        """Анализирует строки лога на наличие скорости и AppID"""

        apps = {}
        speed = -1.0
        d_app = ""

        for line in logs:
            state_change_match = self._State_Change_Pattern.search(line)
            if state_change_match:
                app_id = state_change_match.group(1)
                if app_id in apps:
                    continue
                st = state_change_match.group(2).strip().split(',')[-2].strip()
                if st == self._Fully_Installed:
                    apps[app_id] = True
                continue

            speed_match = self._Speed_Pattern.search(line)
            if speed_match:
                if speed == -1.0:
                    speed = float(speed_match.group(1))  
                continue     

            update_change_match = self._Update_Change_Pattern.search(line)
            if update_change_match:
                val = update_change_match.group(2).strip()
                if val == "None":
                    continue
                else:
                    app_id = update_change_match.group(1)
                    if app_id in apps:
                        continue
                    st = val.split(',')[-2].strip()
                    if st in self._Downloads:
                        d_app = app_id
                        break
                    else:
                        apps[app_id] = True
        return d_app, speed


    def _get_name(self, app_id: str) -> str:
        """
        Возвращает имя приложения по переданному айди
        """

        name = self.apps_names.get(app_id)
        if name:
            return name
        self._update_apps_names()
        name = self.apps_names.get(app_id)
        if not name:
            raise FileNotFoundError(f"no file for id {app_id}")
        return name


    def _get_downloading_apps(self) -> list[str]:
        """
        Считывает директорию steamapps/downloading,
        формируя список загружамеых приложений
        """

        with os.scandir(self.downloading_path) as entries:
            return [entry.name for entry in entries if entry.is_dir()]
        

    def _format_time(self) -> str:
        """
        Возвращает время в отформатированном формате
        """

        return f"[{time.strftime("%Y-%m-%d %H:%M:%S")}]"
        

    def run_monitoring(self, interval: int = 60, iterations: int = 5):
        """
        Запускает мониторинг
        """

        print("\nМониторинг запущен")
        print("-" * 50)

        for i in range(iterations):
            logs = self._get_last_log_lines_reversed(self.log_file, 100)
            app_id, speed = self._parse_steam_logs(logs)
            others = [self._get_name(x) for x in self._get_downloading_apps() if x != app_id]

            print(self._format_time())

            if app_id:
                if speed <= 0.0:
                    print(f'{self._get_name(app_id)} загружается, скорость измеряется')
                else:
                    print(f'{self._get_name(app_id)} загружается со скоростью {speed} Мбит/с\n')
            else:
                print("Сейчас ничего не загружается")
            if others:
                other_str = "\n".join(others)
                print(f"\nЗагрузка этих приложений приостановлена: \n{other_str}")
            if i < iterations - 1:
                print("-" * 25)
                time.sleep(interval)

        print("-" * 50)
        print(f"Мониторинг завершен ({interval*iterations} с.).")


def main():
    monitor = SteamMonitor()
    monitor.run_monitoring(60, 5)

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\nМониторинг прерван пользователем.\n")
    except Exception as e:
        print(f"\nКритическая ошибка: {e}")