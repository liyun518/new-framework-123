# -*- coding: utf-8 -*-
"""
配置管理器 - 处理配置文件的创建、加载和保存
"""

import os
import configparser
from PyQt5.QtWidgets import QMessageBox


class ConfigManager:
    """配置管理器，处理配置文件创建和加载"""
    
    DEFAULT_CONFIG = {
        'API': {},
        'PROXY': {
            'ENABLE': '0',
            'HTTP': '',
            'HTTPS': ''
        },
        'ALGO_HTTP': {
            'USE_HTTPX': '0',
            'HTTP2': '0'
        },
        'SETTINGS': {
            'REQUEST_DELAY_MIN': '300',
            'REQUEST_DELAY_MAX': '1500',
            'RETRY_COUNT': '3',
            'RECV_WINDOW': '60000',
            'CACHE_TTL': '2',
            'DARK_THEME': '1'
        },
        'STRATEGY': {
            'TRAILING_PROFIT_U': '2.0',
            'TRAILING_CALLBACK_RATE': '0.5',
            'LIMIT_PROFIT_U': '2.0',
            'TAKE_PROFIT_U': '2.0',
            'STOP_LOSS_U': '1.0',
            'PROFIT_THRESHOLD': '10.0',
            'MONITOR_TARGET_PROFIT_U': '1.0',
            'FLASH_AUTO_ENABLED': '0',
            'FLASH_AUTO_EXECUTE': '0',
            'FLASH_RET_1M_PCT': '0.8',
            'FLASH_RET_3M_PCT': '1.5',
            'FLASH_QUOTE_VOL_MULT': '2.5',
            'FLASH_QUOTE_VOL_MA_N': '60',
            'FLASH_COOLDOWN_MIN': '5',
            'FLASH_TRAILING_PROFIT_U': '1.0',
            'FLASH_TRAILING_CALLBACK_RATE': '0.5',
            'MAX_MONITOR': '50',
            'ZD_LEN_GRID': '150',
            'ZD_OFFSET_GRID': '3',
            'ZD_FRACTAL_LEN': '5',
            'ZD_USE_MACD': '1',
            'ZD_USE_EMA': '1'
        },
        'ISSUE_TRACKER': {
            'BACKUP_ROOT': os.path.join(os.path.expanduser('~'), 'XiamiBackups'),
            'FONT_SIZE_PT': '16',
            'HIGH_CONTRAST': '1',
            'MODEL_NAME': 'Cascade',
            'VOICE_TTS': '0',
            'VOICE_STT': '0',
            'VOICE_AUTO': '0',
            'VOICE_RATE': '220',
            'VOICE_LANG': 'zh-CN'
        }
    }
    
    def __init__(self, config_path="config.ini"):
        self.config_path = config_path
        self.config = configparser.ConfigParser()
        
    def check_and_create_config(self) -> bool:
        """检查配置文件，如果不存在则创建模板"""
        if not os.path.exists(self.config_path):
            try:
                self._create_default_config()
                self._show_first_run_message()
                return False
            except Exception as e:
                QMessageBox.critical(None, "错误", f"创建配置文件失败: {e}")
                return False
        return True
    
    def _create_default_config(self):
        """创建默认配置文件"""
        config = configparser.ConfigParser()
        
        # API部分
        config["API"] = {}
        for i in range(1, 31):
            config["API"][f"API_KEY_{i}"] = ""
            config["API"][f"API_SECRET_{i}"] = ""
        
        # 其他部分
        for section, options in self.DEFAULT_CONFIG.items():
            if section != 'API':
                config[section] = options
        
        with open(self.config_path, "w", encoding="utf-8") as f:
            config.write(f)
    
    def _show_first_run_message(self):
        """显示首次运行提示"""
        msg_box = QMessageBox()
        msg_box.setWindowTitle("配置文件创建")
        msg_box.setText("检测到首次运行，已创建配置文件模板 config.ini")
        msg_box.setInformativeText("请打开 config.ini 文件，填写您的API密钥后重新启动程序。")
        msg_box.setIcon(QMessageBox.Information)
        msg_box.exec_()
    
    def load_config(self) -> bool:
        """加载配置文件"""
        try:
            encodings = ['utf-8', 'gbk', 'utf-8-sig', 'latin-1']
            
            for encoding in encodings:
                try:
                    with open(self.config_path, 'r', encoding=encoding) as f:
                        self.config.read_string(f.read())
                    try:
                        self._migrate_strategy_defaults_if_needed()
                    except Exception:
                        pass
                    try:
                        self._migrate_issue_tracker_defaults_if_needed()
                    except Exception:
                        pass
                    return True
                except UnicodeDecodeError:
                    continue
            
            # 所有编码都失败，尝试直接读取
            self.config.read(self.config_path)
            try:
                self._migrate_strategy_defaults_if_needed()
            except Exception:
                pass
            try:
                self._migrate_issue_tracker_defaults_if_needed()
            except Exception:
                pass
            return True
            
        except Exception as e:
            print(f"加载配置文件失败: {e}")
            return False

    def _migrate_strategy_defaults_if_needed(self):
        """配置迁移：将旧默认值升级到新默认值（仅对旧默认做迁移，减少误伤）。"""
        try:
            if not self.config.has_section('STRATEGY'):
                return

            changed = False

            # 补齐新键
            if not self.config.has_option('STRATEGY', 'TAKE_PROFIT_U'):
                try:
                    v = self.DEFAULT_CONFIG.get('STRATEGY', {}).get('TAKE_PROFIT_U', '2.0')
                except Exception:
                    v = '2.0'
                self.set('STRATEGY', 'TAKE_PROFIT_U', v)
                changed = True

            # 仅当仍为“旧默认值”时做升级
            def _getf(opt: str, fallback: float) -> float:
                try:
                    return float(self.get_float('STRATEGY', opt, fallback))
                except Exception:
                    return float(fallback)

            cb = _getf('TRAILING_CALLBACK_RATE', 0.0)
            sl = _getf('STOP_LOSS_U', 0.0)
            tp = _getf('TAKE_PROFIT_U', 0.0)

            if abs(cb - 2.0) < 1e-9:
                self.set('STRATEGY', 'TRAILING_CALLBACK_RATE', '0.5')
                changed = True
            if abs(sl - 5.0) < 1e-9:
                self.set('STRATEGY', 'STOP_LOSS_U', '1.0')
                changed = True
            if abs(tp - 10.0) < 1e-9:
                self.set('STRATEGY', 'TAKE_PROFIT_U', '2.0')
                changed = True

            if changed:
                try:
                    self.save()
                except Exception:
                    pass
        except Exception:
            return

    def _migrate_issue_tracker_defaults_if_needed(self):
        try:
            if not self.config.has_section('ISSUE_TRACKER'):
                self.config.add_section('ISSUE_TRACKER')

            changed = False
            if not self.config.has_option('ISSUE_TRACKER', 'BACKUP_ROOT'):
                try:
                    v = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('BACKUP_ROOT')
                except Exception:
                    v = os.path.join(os.path.expanduser('~'), 'XiamiBackups')
                self.set('ISSUE_TRACKER', 'BACKUP_ROOT', v)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'FONT_SIZE_PT'):
                try:
                    v2 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('FONT_SIZE_PT', '16')
                except Exception:
                    v2 = '16'
                self.set('ISSUE_TRACKER', 'FONT_SIZE_PT', v2)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'HIGH_CONTRAST'):
                try:
                    v3 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('HIGH_CONTRAST', '1')
                except Exception:
                    v3 = '1'
                self.set('ISSUE_TRACKER', 'HIGH_CONTRAST', v3)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'MODEL_NAME'):
                try:
                    v4 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('MODEL_NAME', 'Cascade')
                except Exception:
                    v4 = 'Cascade'
                self.set('ISSUE_TRACKER', 'MODEL_NAME', v4)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'VOICE_TTS'):
                try:
                    v5 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('VOICE_TTS', '0')
                except Exception:
                    v5 = '0'
                self.set('ISSUE_TRACKER', 'VOICE_TTS', v5)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'VOICE_STT'):
                try:
                    v6 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('VOICE_STT', '0')
                except Exception:
                    v6 = '0'
                self.set('ISSUE_TRACKER', 'VOICE_STT', v6)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'VOICE_AUTO'):
                try:
                    v7 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('VOICE_AUTO', '0')
                except Exception:
                    v7 = '0'
                self.set('ISSUE_TRACKER', 'VOICE_AUTO', v7)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'VOICE_RATE'):
                try:
                    v8 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('VOICE_RATE', '220')
                except Exception:
                    v8 = '220'
                self.set('ISSUE_TRACKER', 'VOICE_RATE', v8)
                changed = True

            if not self.config.has_option('ISSUE_TRACKER', 'VOICE_LANG'):
                try:
                    v9 = self.DEFAULT_CONFIG.get('ISSUE_TRACKER', {}).get('VOICE_LANG', 'zh-CN')
                except Exception:
                    v9 = 'zh-CN'
                self.set('ISSUE_TRACKER', 'VOICE_LANG', v9)
                changed = True

            try:
                p = str(self.get('ISSUE_TRACKER', 'BACKUP_ROOT', '') or '').strip()
            except Exception:
                p = ''
            if p:
                try:
                    os.makedirs(p, exist_ok=True)
                except Exception:
                    pass

            if changed:
                try:
                    self.save()
                except Exception:
                    pass
        except Exception:
            return
    
    def load_api_list(self) -> list:
        """加载API列表"""
        api_list = []
        
        if not self.config.has_section('API'):
            return api_list
        
        for i in range(1, 31):
            key_name = f'API_KEY_{i}'
            secret_name = f'API_SECRET_{i}'
            
            try:
                if self.config.has_option('API', key_name) and self.config.has_option('API', secret_name):
                    api_key = self.config.get('API', key_name).strip()
                    api_secret = self.config.get('API', secret_name).strip()
                    
                    if api_key and api_secret and len(api_key) > 10 and len(api_secret) > 10:
                        api_list.append((api_key, api_secret))
            except Exception:
                continue
        
        return api_list
    
    def get(self, section: str, option: str, fallback=None):
        """获取配置项"""
        try:
            return self.config.get(section, option)
        except (configparser.NoSectionError, configparser.NoOptionError):
            return fallback
    
    def get_int(self, section: str, option: str, fallback=0) -> int:
        """获取整数配置项"""
        try:
            return self.config.getint(section, option)
        except (configparser.NoSectionError, configparser.NoOptionError, ValueError):
            return fallback
    
    def get_float(self, section: str, option: str, fallback=0.0) -> float:
        """获取浮点数配置项"""
        try:
            return self.config.getfloat(section, option)
        except (configparser.NoSectionError, configparser.NoOptionError, ValueError):
            return fallback
    
    def get_bool(self, section: str, option: str, fallback=False) -> bool:
        """获取布尔配置项"""
        try:
            value = self.config.get(section, option).strip().lower()
            return value in ('1', 'true', 'yes', 'on')
        except (configparser.NoSectionError, configparser.NoOptionError):
            return fallback
    
    def set(self, section: str, option: str, value):
        """设置配置项"""
        if not self.config.has_section(section):
            self.config.add_section(section)
        self.config.set(section, option, str(value))
    
    def save(self) -> bool:
        """保存配置文件"""
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                self.config.write(f)
            return True
        except Exception as e:
            print(f"保存配置文件失败: {e}")
            return False
    
    def get_proxy_settings(self) -> tuple:
        """获取代理设置"""
        enable = self.get_bool('PROXY', 'ENABLE', False)
        http_proxy = self.get('PROXY', 'HTTP', '')
        https_proxy = self.get('PROXY', 'HTTPS', '')
        
        # 允许环境变量覆盖
        env_http = os.environ.get("HTTP_PROXY") or os.environ.get("http_proxy") or ""
        env_https = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""
        
        if env_http and not http_proxy:
            http_proxy = env_http
        if env_https and not https_proxy:
            https_proxy = env_https
        
        proxies = {}
        if http_proxy:
            proxies["http"] = http_proxy
        if https_proxy:
            proxies["https"] = https_proxy
        
        return enable, proxies
    
    def get_strategy_settings(self) -> dict:
        """获取策略设置"""
        return {
            'trailing_profit_u': self.get_float('STRATEGY', 'TRAILING_PROFIT_U', 3.0),
            'trailing_callback_rate': self.get_float('STRATEGY', 'TRAILING_CALLBACK_RATE', 2.0),
            'limit_profit_u': self.get_float('STRATEGY', 'LIMIT_PROFIT_U', 2.0),
            'stop_loss_u': self.get_float('STRATEGY', 'STOP_LOSS_U', 5.0),
            'profit_threshold': self.get_float('STRATEGY', 'PROFIT_THRESHOLD', 10.0)
        }
