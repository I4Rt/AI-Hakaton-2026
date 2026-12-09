from .client_protocol import ClientProtocol

from src.dto.mail_dto import MailBodyDTO

from loguru import logger
import requests


class SMTPClient(ClientProtocol):

    def __init__(
            self,
            server_host: str,
            server_port: int,
            mail_route:  str, 
            sec_key:     str,    
        ):
        self.__server_host = server_host
        # self.__server_port = server_port
        

        self.__mail_route  = mail_route


        self.__sec_key     = sec_key

        self.__initialized = False

    def on_startup_initialization(self):
        try:
            headers = {
                "Authorization": f"Bearer {self.__sec_key}",
                "Content-Type": "application/json",
            }
            response = requests.post(
                f"{self.__server_host}/docs",
                headers=headers,
                timeout=15,
            )
            self.__initialized = True
        except Exception as e:
            raise self.ClientUnreachableException()

    def send_mail(
        self,
        mail_body: MailBodyDTO
    ) -> bool:
        if not self.__initialized:
            raise self.ClientNotInitializedException()
        try:
            headers = {
                "Authorization": f"Bearer {self.__sec_key}",
                "Content-Type": "application/json",
            }
            route = f"{self.__server_host}{self.__mail_route}"
            logger.debug(route)
            response = requests.post(
                route,
                headers=headers,
                data=mail_body.model_dump_json(),
                timeout=15,
            )
            if response.status_code == requests.codes.ok:
                return True
            logger.warning(f'SMTPClient.send_mail: Bad response status code {response.status_code}')
            return False
        except Exception as e:
            raise self.ClientUnmatchedException(f'SMTPClient.send_mail: Exception {e}')
         