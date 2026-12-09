from src.clients.diskcache_client import DiskcacheClient
from src.dto.training_dto import ModelType, TrainingMode
from src.tools.billing_preset import (
    get_default_epoch_billing_multuplicator,
    get_default_model_billing_multiplicator,
    get_default_samples_billing_multuplicator,
    get_default_tokens_billing_multuplicator,
    get_default_train_mode_billing_multiplicator
)

from .service_protocol import ServiceProtocol

from loguru import logger

class DiskcacheService(ServiceProtocol):

    __MODEL_MULT_ROUTE   = 'model_multiplicator'
    __MODE_MULT_ROUTE    = 'mode_multiplicator'
    __EPOCH_MULT_ROUTE   = 'epoch_multiplicator'
    __SAMPLES_MULT_ROUTE = 'samples_multiplicator'
    __TOKENS_MULT_ROUTE  = 'tokens_multiplicator'

    
    def __init__(
        self,
        diskcache_client: DiskcacheClient
    ):
        self.__diskcache_client = diskcache_client
        self.__service_initialized = False

    def on_startup_initialization(self):
        try:
            model_dict = self.__diskcache_client.get(
                self.__MODEL_MULT_ROUTE
            )
        except Exception as e:
            self.__diskcache_client.put(
                self.__MODEL_MULT_ROUTE,
                get_default_model_billing_multiplicator()
            )
            logger.info('DiskcacheService: Initialization - Created MODEL billing dictionary')

        try:
            mode_dict = self.__diskcache_client.get(
                self.__MODE_MULT_ROUTE
            )
        except Exception as e:
            self.__diskcache_client.put(
                self.__MODE_MULT_ROUTE,
                get_default_train_mode_billing_multiplicator()
            )
            logger.info('DiskcacheService: Initialization - Created MODE billing dictionary')

        try:
            epoch_mult = self.__diskcache_client.get(
                self.__EPOCH_MULT_ROUTE
            )
        except Exception as e:
            self.__diskcache_client.put(
                self.__EPOCH_MULT_ROUTE,
                get_default_epoch_billing_multuplicator()
            )
            logger.info('DiskcacheService: Initialization - Created EPOCH billing multiplicator')

        try:
            samples_mult = self.__diskcache_client.get(
                self.__SAMPLES_MULT_ROUTE
            )
        except Exception as e:
            self.__diskcache_client.put(
                self.__SAMPLES_MULT_ROUTE,
                get_default_samples_billing_multuplicator()
            )
            logger.info('DiskcacheService: Initialization - Created SAMPLES billing multiplicator')

        try:
            tokens_mult = self.__diskcache_client.get(
                self.__TOKENS_MULT_ROUTE
            )
        except Exception as e:
            self.__diskcache_client.put(
                self.__TOKENS_MULT_ROUTE,
                get_default_tokens_billing_multuplicator()
            )
            logger.info('DiskcacheService: Initialization - Created TOKENS billing multiplicator')

        self.__service_initialized = True

    def get_model_billing_multiplicator(
        self,
        model_type: ModelType
    ):
        if not self.__service_initialized: 
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__MODEL_MULT_ROUTE)[model_type]
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_model_billing_multiplicator: {e}'
            )

    def get_training_mode_billing_multiplicator(
        self,
        training_mode: TrainingMode
    ):
        if not self.__service_initialized: 
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__MODE_MULT_ROUTE)[training_mode]
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_training_mode_billing_multiplicator: {e}'
            )

    def get_epoch_billing_multiplicator(
        self,
    ):
        if not self.__service_initialized: 
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__EPOCH_MULT_ROUTE)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_epoch_billing_multiplicator: {e}'
            )

    def get_samples_billing_multiplicator(
        self,
    ):
        if not self.__service_initialized: 
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__SAMPLES_MULT_ROUTE)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_samples_billing_multiplicator: {e}'
            )

    def get_tokens_billing_multiplicator(
        self,
    ):
        if not self.__service_initialized: 
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__TOKENS_MULT_ROUTE)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_tokens_billing_multiplicator: {e}'
            )

    def patch_model_billing_multiplicator(
        self,
        model_type: ModelType,
        multiplicator: float
    ):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            model_dict = self.__diskcache_client.get(self.__MODEL_MULT_ROUTE)
            model_dict[model_type] = multiplicator
            self.__diskcache_client.put(self.__MODEL_MULT_ROUTE, model_dict)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.patch_model_billing_multiplicator: {e}'
            )

    def patch_training_mode_billing_multiplicator(
        self,
        training_mode: TrainingMode,
        multiplicator: float
    ):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            mode_dict = self.__diskcache_client.get(self.__MODE_MULT_ROUTE)
            mode_dict[training_mode] = multiplicator
            self.__diskcache_client.put(self.__MODE_MULT_ROUTE, mode_dict)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.patch_training_mode_billing_multiplicator: {e}'
            )

    def patch_epoch_billing_multiplicator(
        self,
        multiplicator: float
    ):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            self.__diskcache_client.put(
                self.__EPOCH_MULT_ROUTE,
                multiplicator
            )
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.patch_epoch_billing_multiplicator: {e}'
            )

    def patch_samples_billing_multiplicator(
        self,
        multiplicator: float
    ):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            self.__diskcache_client.put(
                self.__SAMPLES_MULT_ROUTE,
                multiplicator
            )
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.patch_samples_billing_multiplicator: {e}'
            )

    def patch_tokens_billing_multiplicator(
        self,
        multiplicator: float
    ):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            self.__diskcache_client.put(
                self.__TOKENS_MULT_ROUTE,
                multiplicator
            )
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.patch_tokens_billing_multiplicator: {e}'
            )

    def get_model_billing_multiplicators(self):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__MODEL_MULT_ROUTE)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_model_billing_multiplicators: {e}'
            )

    def get_training_mode_billing_multiplicators(self):
        if not self.__service_initialized:
            raise self.ServiceNotInitolizedException()

        try:
            return self.__diskcache_client.get(self.__MODE_MULT_ROUTE)
        except Exception as e:
            raise self.KeyNotFoundException(
                f'DiskcacheService.get_training_mode_billing_multiplicators: {e}'
            )
    

    class KeyNotFoundException(Exception):
        pass

