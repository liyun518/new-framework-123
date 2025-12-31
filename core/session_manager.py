# -*- coding: utf-8 -*-
"""
会话管理器 - HTTP会话管理，支持重试和代理
"""

import requests
from requests.adapters import HTTPAdapter
from requests.packages.urllib3.util.retry import Retry
from typing import Optional, Dict


class SessionManager:
    """HTTP会话管理器"""
    
    _direct_session: Optional[requests.Session] = None
    _proxy_session: Optional[requests.Session] = None
    
    DEFAULT_HEADERS = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Accept': 'application/json',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
    }
    
    @classmethod
    def create_session(cls, use_proxy: bool = False, proxies: Dict = None) -> requests.Session:
        """
        创建带重试策略的会话
        
        Args:
            use_proxy: 是否使用代理
            proxies: 代理配置字典
        """
        session = requests.Session()
        session.trust_env = True
        
        if use_proxy and proxies:
            session.proxies.update(proxies)
        
        # 设置重试策略
        retry_strategy = Retry(
            total=3,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST", "PUT", "DELETE"],
            backoff_factor=1,
        )
        
        adapter = HTTPAdapter(
            max_retries=retry_strategy, 
            pool_connections=10, 
            pool_maxsize=10
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        
        session.headers.update(cls.DEFAULT_HEADERS)
        
        return session
    
    @classmethod
    def get_direct_session(cls) -> requests.Session:
        """获取直连会话对象（用于fapi等普通接口）"""
        if cls._direct_session is None:
            cls._direct_session = cls.create_session(use_proxy=False)
        return cls._direct_session
    
    @classmethod
    def get_proxy_session(cls, proxies: Dict = None) -> requests.Session:
        """获取代理会话对象（仅用于algo-fapi等容易触发WAF的接口）"""
        if cls._proxy_session is None:
            cls._proxy_session = cls.create_session(use_proxy=True, proxies=proxies)
        return cls._proxy_session
    
    @classmethod
    def reset_sessions(cls):
        """重置所有会话"""
        if cls._direct_session:
            cls._direct_session.close()
            cls._direct_session = None
        if cls._proxy_session:
            cls._proxy_session.close()
            cls._proxy_session = None
