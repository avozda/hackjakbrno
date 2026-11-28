import { ListGroup, Typography } from 'heroui-native';
import { View } from 'react-native';

import { Icon } from './icons';
import { Page, TopBar } from './layout';
import { Mascot } from './Mascot';
import type { Role } from './storage';

// First launch: which view this phone uses. Remembered; switchable later from either view.
export function RoleScreen({ onChoose }: { onChoose: (role: Role) => void }) {
  return (
    <View className="flex-1 bg-background">
      <TopBar />
      <Page>
        <View className="items-center pt-2">
          <Mascot size={96} />
        </View>
        <Typography.Heading type="h3">Kdo aplikaci používá?</Typography.Heading>
        <ListGroup>
          <ListGroup.Item onPress={() => onChoose('nurse')}>
            <ListGroup.ItemPrefix>
              <Icon name="list" />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Sestra</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>Příjem pacientů a kontrola odhadů</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
            <ListGroup.ItemSuffix />
          </ListGroup.Item>
          <ListGroup.Item onPress={() => onChoose('patient')}>
            <ListGroup.ItemPrefix>
              <Icon name="camera" />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Pacient</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>Fotky vlastního jídla</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
            <ListGroup.ItemSuffix />
          </ListGroup.Item>
          <ListGroup.Item onPress={() => onChoose('ward')}>
            <ListGroup.ItemPrefix>
              <Icon name="home" />
            </ListGroup.ItemPrefix>
            <ListGroup.ItemContent>
              <ListGroup.ItemTitle>Sestra · více pacientů (beta)</ListGroup.ItemTitle>
              <ListGroup.ItemDescription>Seznam pacientů, rozdávání a sběr podnosů</ListGroup.ItemDescription>
            </ListGroup.ItemContent>
            <ListGroup.ItemSuffix />
          </ListGroup.Item>
        </ListGroup>
      </Page>
    </View>
  );
}
