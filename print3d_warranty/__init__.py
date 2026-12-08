from . import models


def _post_init(env):
    env['print3d.warranty.demo']._retranslate_quotes()
