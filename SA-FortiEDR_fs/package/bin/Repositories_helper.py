import json
import logging

from solnlib import conf_manager, log
from FortiEDR_API import get_fortiedr_account, FortiEDRAPI
from splunklib import modularinput as smi

ADDON_NAME = "SA-FortiEDR_fs"


def logger_for_input(input_name: str) -> logging.Logger:
    return log.Logs().get_logger(f"{ADDON_NAME.lower()}_{input_name}")


def get_data_from_api(
    logger: logging.Logger,
    forti_api: FortiEDRAPI,
):
    logger.info("Getting Repository data via FortiEDR API")
    return forti_api.fetch_repositories()


def validate_input(definition: smi.ValidationDefinition):
    return


def stream_events(inputs: smi.InputDefinition, event_writer: smi.EventWriter):
    for input_name, input_item in inputs.inputs.items():
        normalized_input_name = input_name.split("/")[-1]
        logger = logger_for_input(normalized_input_name)
        try:
            session_key = inputs.metadata["session_key"]
            log_level = conf_manager.get_log_level(
                logger=logger,
                session_key=session_key,
                app_name=ADDON_NAME,
                conf_name="sa-fortiedr_fs_settings",
            )
            logger.setLevel(log_level)
            log.modular_input_start(logger, normalized_input_name)
            fortiedr_account = get_fortiedr_account(
                session_key, input_item.get("account"), logger
            )
            forti_api = FortiEDRAPI(fortiedr_account, logger)
            data = get_data_from_api(logger, forti_api)
            counter = 0
            sourcetype = "FortiEDR:Repositories"
            for result in data:
                try:
                    repositories = json.loads(result)
                except Exception as e:
                    logger.error(f"Failed to parse result: {result}, error: {e}")
                    continue
                for repository in repositories:
                    counter += 1
                    event_writer.write_event(
                        smi.Event(
                            data=json.dumps(
                                repository, ensure_ascii=False, default=str
                            ),
                            index=input_item.get("index"),
                            sourcetype=sourcetype,
                        )
                    )
            log.events_ingested(
                logger,
                input_name,
                sourcetype,
                counter,
                input_item.get("index"),
                account=input_item.get("account"),
            )
            log.modular_input_end(logger, normalized_input_name)
        except Exception as e:
            log.log_exception(
                logger,
                e,
                "FortiEDR Repository Exception",
                msg_before=f"Exception raised while ingesting data for {normalized_input_name}: ",
            )
