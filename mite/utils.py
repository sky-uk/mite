import asyncio
import importlib

import msgpack


def unpack_msg(msg):  # pragma: no cover
    return msgpack.unpackb(msg, use_list=False, raw=False, strict_map_key=False)


def pack_msg(msg):  # pragma: no cover
    return msgpack.packb(msg, use_bin_type=True)


def spec_import(spec):
    module, attr = spec.split(":", 1)
    return getattr(importlib.import_module(module), attr)


async def sleep(delay, always=False, **kwargs):  # pragma: no cover
    await asyncio.sleep(delay, **kwargs)


def _msg_backend_module(opts):
    msg_backend = opts["--message-backend"]
    if msg_backend == "nanomsg":
        from . import nanomsg

        return nanomsg
    elif msg_backend == "ZMQ":
        from . import zmq

        return zmq
    else:
        raise ValueError(f"Unsupported backend {msg_backend}")


def missing_dependency(error, entry_point):
    """The name of the module ``entry_point``'s plugin needs but that isn't
    installed (e.g. its optional extra wasn't installed), or None if the
    import failed for another reason, such as the plugin itself being
    broken or missing."""
    if not isinstance(error, ModuleNotFoundError) or not error.name:
        return None
    plugin_package = entry_point.value.split(":")[0].split(".")[0]
    if error.name.split(".")[0] == plugin_package:
        return None
    return error.name


def log_missing_dependencies(logger, what, missing):
    """Log, once and at INFO, the plugins skipped because a module they need
    isn't installed: {plugin name: module}. That's normal when a plugin's
    optional extra isn't installed, so it isn't a warning."""
    if missing:
        plugins = ", ".join(f"{name} (needs {module})" for name, module in sorted(missing.items()))
        logger.info(f"Not loading {what} from plugins whose dependencies aren't installed: {plugins}")
