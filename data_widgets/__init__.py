from .base import DataLoadResult, DataRequest, PlotSeries
from .registry import DataWidgetRegistry
from .toy_econometric import PROVIDER_ID, ToyEconometricDataWidget, load_toy_econometric_data
from .quotes import QuotesWorkspace


DATA_WIDGETS = DataWidgetRegistry()
DATA_WIDGETS.register(PROVIDER_ID, ToyEconometricDataWidget)
DATA_WIDGETS.register(QuotesWorkspace.provider_id, QuotesWorkspace)

__all__ = [
    "DATA_WIDGETS",
    "DataLoadResult",
    "DataRequest",
    "DataWidgetRegistry",
    "PlotSeries",
    "ToyEconometricDataWidget",
    "QuotesWorkspace",
    "load_toy_econometric_data",
]