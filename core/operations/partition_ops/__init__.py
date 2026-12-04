from .create import CreatePartitionOperation
from .delete import DeletePartitionOperation
from .resize import ResizePartitionOperation
from .format import FormatPartitionOperation
from .change_label import ChangeLabelOperation
from .change_drive_letter import ChangeDriveLetterOperation
from .clone_partition import ClonePartitionOperation
from .check_filesystem import CheckFilesystemOperation
from .defragment import DefragmentOperation
from .set_active import SetActiveOperation
from .hide_partition import HidePartitionOperation
from .set_readonly import SetReadOnlyOperation
from .wipe_partition import WipePartitionOperation
from .recover_partition import RecoverPartitionOperation
from .merge import MergePartitionsOperation
from .convert_type import ConvertPartitionTypeOperation
from .change_cluster_size import ChangeClusterSizeOperation

__all__ = [
    'CreatePartitionOperation',
    'DeletePartitionOperation',
    'ResizePartitionOperation',
    'FormatPartitionOperation',
    'ChangeLabelOperation',
    'ChangeDriveLetterOperation',
    'ClonePartitionOperation',
    'CheckFilesystemOperation',
    'DefragmentOperation',
    'SetActiveOperation',
    'HidePartitionOperation',
    'SetReadOnlyOperation',
    'WipePartitionOperation',
    'RecoverPartitionOperation',
    'MergePartitionsOperation',
    'ConvertPartitionTypeOperation',
    'ChangeClusterSizeOperation'
]
