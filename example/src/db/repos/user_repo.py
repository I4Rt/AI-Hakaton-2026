from .base_repo import BaseRepo
from src.db.models.user_model import UserModel
from src.db.models.s3_file_model import S3FileModel
from src.db.models.detection_model import DetectionModel
from src.db.repos.detection_model_repo import release_models_storage
from src.dto.user_dto import UserDTO, UserCredentialsDTO
from src.dto.s3_file_dto import S3ObjectRefDTO
from src.tools.user_role import UserRole

from sqlalchemy.exc import IntegrityError
from uuid import UUID

class UserRepo(BaseRepo):

    _model = UserModel

    def create_user(
        self,
        login:         str,
        mail:          str,
        password_hash: str,
        user_name:     str | None = None,
        role:          UserRole   = UserRole.CONSUMER
    ) -> UserDTO:
        """Создаёт пользователя. Логин и почта уникальны на уровне БД."""
        with self._db_ses_maker.get_session() as ses:
            user = UserModel(
                login         = login,
                mail          = mail,
                password_hash = password_hash,
                user_name     = user_name,
                role          = role
            )
            ses.add(user)
            try:
                ses.flush()
            except IntegrityError as e:
                raise self.EntityAlreadyExistsException(
                    f'User with login "{login}" or mail "{mail}" already exists'
                ) from e
            # DTO собирается внутри сессии: после закрытия объект ORM отсоединяется
            return UserDTO.model_validate(user)

    def update_user(
        self,
        user_id: UUID,
        password_hash: str,
        user_name: str
    ) -> UserDTO:
        with self._db_ses_maker.get_session() as ses:
            user = ses.query(UserModel).filter(UserModel.id == user_id).one_or_none()
            if user is None:
                raise self.EntityNotFoundException(
                    f'User with id {user_id} does not exist'
                )
            user.password_hash = password_hash
            user.user_name     = user_name

            ses.add(user)
            ses.commit()

            return UserDTO.model_validate(user)

    def update_user_safe(
            self,
            user_id: UUID,
            user_name: str,
        ) -> UserDTO:
            with self._db_ses_maker.get_session() as ses:
                user = ses.query(UserModel).filter(UserModel.id == user_id).one_or_none()
                if user is None:
                    raise self.EntityNotFoundException(
                        f'User with id {user_id} does not exist'
                    )
                user.user_name     = user_name
    
                ses.add(user)
                ses.commit()
    
                return UserDTO.model_validate(user)

    def set_avatar(
        self,
        user_id: UUID,
        s3_link: str,
        s3_key:  str
    ) -> tuple[UserDTO | None, str | None]:
        """Записывает новую ссылку/ключ аватара пользователя.

        Возвращает пару (обновлённый пользователь, прежний ключ аватара в S3).
        Прежний ключ нужен слою сервиса, чтобы удалить старый объект уже после
        успешного коммита. Если пользователь не найден — (None, None).
        """
        with self._db_ses_maker.get_session() as ses:
            user = ses.get(UserModel, user_id)
            if user is None:
                return None, None

            old_key = user.s3_logo_key

            user.s3_logo_link = s3_link
            user.s3_logo_key  = s3_key

            ses.flush()
            return UserDTO.model_validate(user), old_key

    def get_by_id(self, user_id: UUID) -> UserDTO | None:
        with self._db_ses_maker.get_session() as ses:
            user = ses.get(UserModel, user_id)
            return UserDTO.model_validate(user) if user else None

    def get_credentials_by_login(self, login: str) -> UserCredentialsDTO | None:
        """Отдаёт пользователя вместе с хэшем пароля — только для аутентификации."""
        with self._db_ses_maker.get_session() as ses:
            user = ses.query(UserModel).filter(UserModel.login == login).one_or_none()
            return UserCredentialsDTO.model_validate(user) if user else None

    def delete_user(self, user_id: UUID) -> tuple[bool, list[S3ObjectRefDTO]]:
        """Удаляет пользователя. Связанные сущности удаляются каскадом на уровне БД.

        Возвращает пару (был ли удалён, список объектов S3 к удалению).
        В список входят аватар пользователя, прогоны его моделей и все его файлы
        в S3FileModel: их строки уходят каскадом, но сами объекты в S3 сервис
        удаляет отдельно уже после успешного коммита.
        """
        with self._db_ses_maker.get_session() as ses:
            user = ses.get(UserModel, user_id)
            if user is None:
                return False, []

            refs = release_models_storage(
                ses,
                ses.query(DetectionModel).filter(DetectionModel.user_id == user_id).all()
            )
            refs += [
                S3ObjectRefDTO(bucket=bucket, key=key, content_type=content_type)
                for bucket, key, content_type in
                ses.query(S3FileModel.s3_bucket, S3FileModel.s3_key, S3FileModel.content_type)
                   .filter(S3FileModel.user_id == user_id)
                   .all()
            ]
            if user.s3_logo_key:
                refs.append(S3ObjectRefDTO(key=user.s3_logo_key))

            ses.delete(user)
            return True, refs

    def list_users(self) -> list[UserDTO]:
        with self._db_ses_maker.get_session() as ses:
            users = ses.query(UserModel).order_by(UserModel.created_at).all()
            return [UserDTO.model_validate(user) for user in users]

    # ------------------------------------------------------------------ #
    # Баланс токенов                                                      #
    # ------------------------------------------------------------------ #

    def get_balance(self, user_id: UUID) -> int | None:
        with self._db_ses_maker.get_session() as ses:
            user = ses.get(UserModel, user_id)
            return user.available_tokens if user is not None else None

    def increase_balance(self, user_id: UUID, amount: int) -> int | None:
        """Пополняет баланс. Возвращает новый остаток или None, если нет пользователя."""
        with self._db_ses_maker.get_session() as ses:
            user = ses.get(UserModel, user_id)
            if user is None:
                return None
            user.available_tokens = user.available_tokens + amount
            ses.flush()
            return user.available_tokens

    def charge_tokens(self, user_id: UUID, cost: int) -> tuple[int, bool] | None:
        """Списывает cost целиком, только если его хватает на балансе.

        Строка пользователя блокируется до конца транзакции, поэтому два
        одновременных списания применяются по очереди и не затирают друг друга.
        Возвращает (новый_остаток, хватило_ли) или None, если нет
        пользователя. `enough=False` — списания не было, баланс не изменился.
        """
        with self._db_ses_maker.get_session() as ses:
            user = ses.get(UserModel, user_id, with_for_update=True)
            if user is None:
                return None
            enough = user.available_tokens >= cost
            if enough:
                user.available_tokens = user.available_tokens - cost
                ses.flush()
            
            return user.available_tokens, enough

    def change_password(
        self,
        user_id: UUID,
        password_hash: str
    ): 
        with self._db_ses_maker.get_session() as ses:
            user = ses.query(UserModel).filter(UserModel.id == user_id).one_or_none()
            if user is None:
                raise self.EntityNotFoundException(
                    f'User with id {user_id} does not exist'
                )
            user.password_hash = password_hash

            ses.add(user)
            ses.commit()

            return UserDTO.model_validate(user)

    def get_by_mail(
        self,
        mail:str
    ):
        with self._db_ses_maker.get_session() as ses:
            user = ses.query(UserModel).where(UserModel.mail == mail).one_or_none()
            return UserDTO.model_validate(user) if user else None