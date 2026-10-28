import json
import logging

from solnlib import conf_manager, log
from solnlib.modular_input import checkpointer
from FortiEDR_API import get_fortiedr_account, FortiEDRAPI
from splunklib import modularinput as smi
from datetime import datetime, timedelta, UTC

ADDON_NAME = "SA-FortiEDR_fs"


def logger_for_input(input_name: str) -> logging.Logger:
    return log.Logs().get_logger(f"{ADDON_NAME.lower()}_{input_name}")


def get_data_from_api(
    logger: logging.Logger,
    forti_api: FortiEDRAPI,
    start_date: datetime,
    end_date: datetime,
):
    logger.info("Getting Event data via FortiEDR API")
    return forti_api.fetch_events(start_date, end_date)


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
            checkpoint = checkpointer.KVStoreCheckpointer(
                normalized_input_name, session_key, ADDON_NAME
            )
            fortiedr_account = get_fortiedr_account(
                session_key, input_item.get("account"), logger
            )
            forti_api = FortiEDRAPI(fortiedr_account, logger)

            start_date_checkpointed = checkpoint.get("forti_last_fetched_exceptions")
            configured_start_date = input_item.get("startDate")
            if start_date_checkpointed is not None:
                start_date = datetime.fromtimestamp(
                    float(start_date_checkpointed), tz=UTC
                )
            elif configured_start_date:
                start_date = datetime.strptime(
                    configured_start_date, "%Y-%m-%d"
                ).replace(tzinfo=UTC)
            else:
                start_date = datetime.now(tz=UTC) - timedelta(days=30)
            end_date = datetime.now(tz=UTC)
            data = get_data_from_api(logger, forti_api, start_date, end_date)
            counter = 0
            sourcetype = "FortiEDR:Events"
            for line in data:
                events = json.loads(line)
                for event in events:
                    event_writer.write_event(
                        smi.Event(
                            data=json.dumps(event, ensure_ascii=False, default=str),
                            index=input_item.get("index"),
                            sourcetype=sourcetype,
                        )
                    )
                    counter += 1
            log.events_ingested(
                logger,
                input_name,
                sourcetype,
                counter,
                input_item.get("index"),
                account=input_item.get("account"),
            )
            checkpoint.update("forti_last_fetched_events", end_date.timestamp())
            log.modular_input_end(logger, normalized_input_name)
        except Exception as e:
            log.log_exception(
                logger,
                e,
                "FortiEDR Event Exception",
                msg_before=f"Exception raised while ingesting data for {normalized_input_name}: ",
            )
