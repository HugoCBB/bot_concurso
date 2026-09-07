import logging

import boto3
from botocore.config import Config

from modules.config.config import setting

logger = logging.getLogger(__name__)


def get_s3_client():
    """Cria o cliente S3.

    Levanta em caso de configuracao invalida, de proposito: antes a excecao era
    engolida e a funcao devolvia None implicitamente, o que adiava a falha ate
    um AttributeError em NoneType no meio de um job de 30 minutos.
    """
    if not setting.s3_endpoint or not setting.s3_access_key or not setting.s3_secret_key:
        raise RuntimeError(
            "Credenciais S3 ausentes. Configure S3_ENDPOINT, S3_ACCESS_KEY e S3_SECRET_KEY."
        )

    return boto3.client(
        "s3",
        endpoint_url=setting.s3_endpoint,
        region_name=setting.s3_region,
        aws_access_key_id=setting.s3_access_key,
        aws_secret_access_key=setting.s3_secret_key,
        config=Config(signature_version="s3v4"),
    )
